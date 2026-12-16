from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from commerceos.models import (
    Expense,
    InventorySnapshot,
    Order,
    OrderLine,
    Organization,
    Product,
    Refund,
    RefundLine,
    Store,
)
from commerceos.schemas import (
    AnalyticsCoverageResponse,
    ExpenseCategoryMetric,
    InventoryHealthResponse,
    InventoryItem,
    ProfitAnalyticsResponse,
    ProfitCurrencyMetric,
    ProfitTrendPoint,
    ProfitTrendResponse,
    SalesAnalyticsResponse,
    SalesCurrencyMetric,
    SalesTrendPoint,
    SalesTrendResponse,
    TopProductMetric,
    TopProductsResponse,
)

SALES_DEFINITION = (
    "Gross sales is completed order line price multiplied by quantity; net sales subtracts "
    "line discounts and merchandise refunds on the refund date. Refunds exclude tax and "
    "shipping. Units sold and order count describe gross completed sales activity."
)
PROFIT_DEFINITION = (
    "Gross profit equals net sales less cost of goods sold. Net sales subtracts merchandise "
    "refunds on their refund date; cost of goods sold reverses the captured unit cost only for "
    "explicitly restocked quantities. Operating profit subtracts recorded operating expenses "
    "on their incurred dates. Expenses are source-reported and are not estimated or allocated. "
    "Tax and shipping treatment follows the amount provided by the source. Results stay grouped "
    "by currency, with no FX conversion."
)
INVENTORY_DEFINITION = (
    "Available units equal on-hand less reserved. Days of cover uses completed units sold "
    "across the selected lookback window; incoming units are reported but excluded."
)


def _gross_margin_pct(gross_profit: Decimal, net_sales: Decimal) -> Decimal | None:
    if net_sales <= 0:
        return None
    return (gross_profit * Decimal(100) / net_sales).quantize(Decimal("0.01"))


def _organization_timezone(session: Session, organization_id: str) -> ZoneInfo:
    timezone_name = session.scalar(
        select(Organization.reporting_timezone).where(Organization.id == organization_id)
    )
    if not timezone_name:
        timezone_name = session.scalar(
            select(Store.timezone)
            .where(Store.organization_id == organization_id)
            .order_by(Store.name, Store.id)
            .limit(1)
        )
    try:
        return ZoneInfo(timezone_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _local_date(value: datetime, timezone: ZoneInfo) -> date:
    return _as_utc(value).astimezone(timezone).date()


def _start_of_day(day: date, timezone: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone).astimezone(UTC)


def _end_exclusive(day: date, timezone: ZoneInfo) -> datetime:
    return _start_of_day(day + timedelta(days=1), timezone)


def _refund_totals_by_currency(
    session: Session, organization_id: str, start: datetime, end: datetime
) -> dict[str, tuple[Decimal, Decimal]]:
    rows = session.execute(
        select(
            Order.currency,
            func.sum(RefundLine.refund_amount).label("refunds"),
            func.sum(RefundLine.restocked_quantity * OrderLine.unit_cost_at_sale).label(
                "cost_of_goods_reversed"
            ),
        )
        .join(Refund, Refund.id == RefundLine.refund_id)
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(
            OrderLine,
            and_(OrderLine.id == RefundLine.order_line_id, OrderLine.order_id == Order.id),
        )
        .join(Store, Store.id == Refund.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Refund.refunded_at >= start,
            Refund.refunded_at < end,
            Refund.refunded_at <= datetime.now(UTC),
        )
        .group_by(Order.currency)
    )
    return {
        row.currency: (Decimal(row.refunds or 0), Decimal(row.cost_of_goods_reversed or 0))
        for row in rows
    }


def _expense_totals_by_currency_and_category(
    session: Session, organization_id: str, start: datetime, end: datetime
) -> tuple[dict[str, Decimal], list[ExpenseCategoryMetric]]:
    rows = session.execute(
        select(
            Expense.currency,
            Expense.category,
            func.sum(Expense.amount).label("amount"),
        )
        .where(
            Expense.organization_id == organization_id,
            Expense.incurred_at >= start,
            Expense.incurred_at < end,
            Expense.incurred_at <= datetime.now(UTC),
        )
        .group_by(Expense.currency, Expense.category)
        .order_by(Expense.currency, Expense.category)
    )
    totals: dict[str, Decimal] = {}
    breakdown = []
    for row in rows:
        amount = Decimal(row.amount or 0)
        totals[row.currency] = totals.get(row.currency, Decimal("0.00")) + amount
        breakdown.append(
            ExpenseCategoryMetric(currency=row.currency, category=row.category, amount=amount)
        )
    return totals, breakdown


def sales_summary(
    session: Session, organization_id: str, start_date: date, end_date: date
) -> SalesAnalyticsResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    totals = (
        select(
            Order.currency.label("currency"),
            func.coalesce(
                func.sum(OrderLine.quantity * OrderLine.unit_price), Decimal("0.00")
            ).label("gross_sales"),
            func.coalesce(func.sum(OrderLine.discount), Decimal("0.00")).label("discounts"),
            func.coalesce(
                func.sum(OrderLine.quantity * OrderLine.unit_price - OrderLine.discount),
                Decimal("0.00"),
            ).label("net_sales"),
            func.coalesce(func.sum(OrderLine.quantity), 0).label("units_sold"),
            func.count(func.distinct(Order.id)).label("orders_count"),
        )
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .group_by(Order.currency)
        .order_by(Order.currency)
    )
    sales_by_currency = {row.currency: row for row in session.execute(totals)}
    refund_totals = _refund_totals_by_currency(
        session,
        organization_id,
        _start_of_day(start_date, timezone),
        _end_exclusive(end_date, timezone),
    )
    metrics = []
    for currency in sorted(set(sales_by_currency) | set(refund_totals)):
        row = sales_by_currency.get(currency)
        refund_amount = refund_totals.get(currency, (Decimal("0.00"), Decimal("0.00")))[0]
        gross_sales = Decimal(row.gross_sales or 0) if row else Decimal("0.00")
        discounts = Decimal(row.discounts or 0) if row else Decimal("0.00")
        metrics.append(
            SalesCurrencyMetric(
                currency=currency,
                gross_sales=gross_sales,
                discounts=discounts,
                refunds=refund_amount,
                net_sales=gross_sales - discounts - refund_amount,
                units_sold=int(row.units_sold) if row else 0,
                orders_count=int(row.orders_count) if row else 0,
            )
        )
    return SalesAnalyticsResponse(
        start_date=start_date,
        end_date=end_date,
        definition=SALES_DEFINITION,
        metrics_by_currency=metrics,
    )


def profit_summary(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
) -> ProfitAnalyticsResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    net_sales_expression = OrderLine.quantity * OrderLine.unit_price - OrderLine.discount
    cogs_expression = OrderLine.quantity * OrderLine.unit_cost_at_sale
    statement = (
        select(
            Order.currency.label("currency"),
            func.coalesce(func.sum(net_sales_expression), Decimal("0.00")).label("net_sales"),
            func.coalesce(func.sum(cogs_expression), Decimal("0.00")).label("cost_of_goods_sold"),
            func.coalesce(func.sum(OrderLine.quantity), 0).label("units_sold"),
            func.count(func.distinct(Order.id)).label("orders_count"),
        )
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Store, Store.id == Order.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .group_by(Order.currency)
        .order_by(Order.currency)
    )
    sales_by_currency = {row.currency: row for row in session.execute(statement)}
    refund_totals = _refund_totals_by_currency(
        session,
        organization_id,
        _start_of_day(start_date, timezone),
        _end_exclusive(end_date, timezone),
    )
    expenses_by_currency, expense_breakdown = _expense_totals_by_currency_and_category(
        session,
        organization_id,
        _start_of_day(start_date, timezone),
        _end_exclusive(end_date, timezone),
    )
    metrics: list[ProfitCurrencyMetric] = []
    for currency in sorted(set(sales_by_currency) | set(refund_totals) | set(expenses_by_currency)):
        row = sales_by_currency.get(currency)
        refund_amount, cost_reversed = refund_totals.get(
            currency, (Decimal("0.00"), Decimal("0.00"))
        )
        base_net_sales = Decimal(row.net_sales or 0) if row else Decimal("0.00")
        net_sales = base_net_sales - refund_amount
        cogs = (Decimal(row.cost_of_goods_sold or 0) if row else Decimal("0.00")) - cost_reversed
        gross_profit = net_sales - cogs
        operating_expenses = expenses_by_currency.get(currency, Decimal("0.00"))
        metrics.append(
            ProfitCurrencyMetric(
                currency=currency,
                refunds=refund_amount,
                net_sales=net_sales,
                cost_of_goods_sold=cogs,
                cost_of_goods_reversed=cost_reversed,
                gross_profit=gross_profit,
                gross_margin_pct=_gross_margin_pct(gross_profit, net_sales),
                operating_expenses=operating_expenses,
                operating_profit=gross_profit - operating_expenses,
                units_sold=int(row.units_sold) if row else 0,
                orders_count=int(row.orders_count) if row else 0,
            )
        )
    return ProfitAnalyticsResponse(
        start_date=start_date,
        end_date=end_date,
        definition=PROFIT_DEFINITION,
        metrics_by_currency=metrics,
        expenses_by_category=expense_breakdown,
    )


def profit_trend(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
) -> ProfitTrendResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    sales_expression = OrderLine.quantity * OrderLine.unit_price - OrderLine.discount
    cogs_expression = OrderLine.quantity * OrderLine.unit_cost_at_sale
    placed_at = Order.placed_at.label("placed_at")
    statement = (
        select(
            placed_at,
            Order.currency.label("currency"),
            func.sum(sales_expression).label("net_sales"),
            func.sum(cogs_expression).label("cost_of_goods_sold"),
        )
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Store, Store.id == Order.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .group_by(placed_at, Order.currency)
        .order_by(placed_at, Order.currency)
    )
    daily: dict[tuple[date, str], tuple[Decimal, Decimal, Decimal, Decimal, Decimal]] = {}
    for row in session.execute(statement):
        key = (_local_date(row.placed_at, timezone), row.currency)
        prior_sales, prior_cogs, refunds, reversed_cogs, expenses = daily.get(
            key, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
        )
        daily[key] = (
            prior_sales + row.net_sales,
            prior_cogs + row.cost_of_goods_sold,
            refunds,
            reversed_cogs,
            expenses,
        )
    refund_statement = (
        select(
            Refund.refunded_at.label("refunded_at"),
            Order.currency.label("currency"),
            func.sum(RefundLine.refund_amount).label("refunds"),
            func.sum(RefundLine.restocked_quantity * OrderLine.unit_cost_at_sale).label(
                "cost_of_goods_reversed"
            ),
        )
        .join(RefundLine, RefundLine.refund_id == Refund.id)
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(
            OrderLine,
            and_(OrderLine.id == RefundLine.order_line_id, OrderLine.order_id == Order.id),
        )
        .join(Store, Store.id == Refund.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Refund.refunded_at >= _start_of_day(start_date, timezone),
            Refund.refunded_at < _end_exclusive(end_date, timezone),
            Refund.refunded_at <= now,
        )
        .group_by(Refund.refunded_at, Order.currency)
        .order_by(Refund.refunded_at, Order.currency)
    )
    for row in session.execute(refund_statement):
        key = (_local_date(row.refunded_at, timezone), row.currency)
        prior_sales, prior_cogs, prior_refunds, prior_reversed, prior_expenses = daily.get(
            key, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
        )
        daily[key] = (
            prior_sales,
            prior_cogs,
            prior_refunds + row.refunds,
            prior_reversed + row.cost_of_goods_reversed,
            prior_expenses,
        )
    expense_statement = (
        select(
            Expense.incurred_at.label("incurred_at"),
            Expense.currency.label("currency"),
            func.sum(Expense.amount).label("amount"),
        )
        .where(
            Expense.organization_id == organization_id,
            Expense.incurred_at >= _start_of_day(start_date, timezone),
            Expense.incurred_at < _end_exclusive(end_date, timezone),
            Expense.incurred_at <= now,
        )
        .group_by(Expense.incurred_at, Expense.currency)
        .order_by(Expense.incurred_at, Expense.currency)
    )
    for row in session.execute(expense_statement):
        key = (_local_date(row.incurred_at, timezone), row.currency)
        prior_sales, prior_cogs, prior_refunds, prior_reversed, prior_expenses = daily.get(
            key, (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
        )
        daily[key] = (
            prior_sales,
            prior_cogs,
            prior_refunds,
            prior_reversed,
            prior_expenses + row.amount,
        )
    points: list[ProfitTrendPoint] = []
    for (day, currency), (base_sales, base_cogs, refunds, reversed_cogs, expenses) in sorted(daily.items()):
        net_sales = base_sales - refunds
        cogs = base_cogs - reversed_cogs
        gross_profit = net_sales - cogs
        points.append(
            ProfitTrendPoint(
                date=day,
                currency=currency,
                refunds=refunds,
                net_sales=net_sales,
                cost_of_goods_sold=cogs,
                cost_of_goods_reversed=reversed_cogs,
                gross_profit=gross_profit,
                gross_margin_pct=_gross_margin_pct(gross_profit, net_sales),
                operating_expenses=expenses,
                operating_profit=gross_profit - expenses,
            )
        )
    return ProfitTrendResponse(
        start_date=start_date,
        end_date=end_date,
        definition=PROFIT_DEFINITION,
        points=points,
    )


def analytics_coverage(session: Session, organization_id: str) -> AnalyticsCoverageResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    sales_bounds = session.execute(
        select(func.min(Order.placed_at), func.max(Order.placed_at))
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at <= now,
        )
    ).one()
    refund_bounds = session.execute(
        select(func.min(Refund.refunded_at), func.max(Refund.refunded_at))
        .join(Store, Store.id == Refund.store_id)
        .where(
            Store.organization_id == organization_id,
            Refund.refunded_at <= now,
        )
    ).one()
    expense_bounds = session.execute(
        select(func.min(Expense.incurred_at), func.max(Expense.incurred_at)).where(
            Expense.organization_id == organization_id,
            Expense.incurred_at <= now,
        )
    ).one()
    inventory_latest = session.scalar(
        select(func.max(InventorySnapshot.observed_at))
        .join(Store, Store.id == InventorySnapshot.store_id)
        .where(
            Store.organization_id == organization_id,
            InventorySnapshot.observed_at <= now,
        )
    )
    sales_currencies = set(session.scalars(
        select(Order.currency)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at <= now,
        )
        .distinct()
        .order_by(Order.currency)
    ).all())
    expense_currencies = set(
        session.scalars(
            select(Expense.currency)
            .where(Expense.organization_id == organization_id, Expense.incurred_at <= now)
            .distinct()
        ).all()
    )
    reporting_start_values = [
        value for value in (sales_bounds[0], refund_bounds[0], expense_bounds[0]) if value is not None
    ]
    reporting_end_values = [
        value for value in (sales_bounds[1], refund_bounds[1], expense_bounds[1]) if value is not None
    ]
    return AnalyticsCoverageResponse(
        sales_start_date=(
            _local_date(min(value for value in (sales_bounds[0], refund_bounds[0]) if value), timezone)
            if sales_bounds[0] or refund_bounds[0]
            else None
        ),
        sales_end_date=(
            _local_date(max(value for value in (sales_bounds[1], refund_bounds[1]) if value), timezone)
            if sales_bounds[1] or refund_bounds[1]
            else None
        ),
        reporting_start_date=(
            _local_date(min(reporting_start_values), timezone) if reporting_start_values else None
        ),
        reporting_end_date=(
            _local_date(max(reporting_end_values), timezone) if reporting_end_values else None
        ),
        inventory_as_of=_local_date(inventory_latest, timezone) if inventory_latest else None,
        currencies=sorted(sales_currencies | expense_currencies),
    )


def sales_trend(
    session: Session, organization_id: str, start_date: date, end_date: date
) -> SalesTrendResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    placed_at = Order.placed_at.label("placed_at")
    statement = (
        select(
            placed_at,
            Order.currency.label("currency"),
            func.sum(OrderLine.quantity * OrderLine.unit_price - OrderLine.discount).label(
                "net_sales"
            ),
            func.sum(OrderLine.quantity).label("units_sold"),
            func.count(func.distinct(Order.id)).label("orders_count"),
        )
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .group_by(placed_at, Order.currency)
        .order_by(placed_at, Order.currency)
    )
    daily: dict[tuple[date, str], tuple[Decimal, int, int, Decimal]] = {}
    for row in session.execute(statement):
        key = (_local_date(row.placed_at, timezone), row.currency)
        prior_sales, prior_units, prior_orders, prior_refunds = daily.get(
            key, (Decimal("0.00"), 0, 0, Decimal("0.00"))
        )
        daily[key] = (
            prior_sales + row.net_sales,
            prior_units + row.units_sold,
            prior_orders + row.orders_count,
            prior_refunds,
        )
    refund_statement = (
        select(
            Refund.refunded_at.label("refunded_at"),
            Order.currency.label("currency"),
            func.sum(RefundLine.refund_amount).label("refunds"),
        )
        .join(RefundLine, RefundLine.refund_id == Refund.id)
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(
            OrderLine,
            and_(OrderLine.id == RefundLine.order_line_id, OrderLine.order_id == Order.id),
        )
        .join(Store, Store.id == Refund.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Refund.refunded_at >= _start_of_day(start_date, timezone),
            Refund.refunded_at < _end_exclusive(end_date, timezone),
            Refund.refunded_at <= now,
        )
        .group_by(Refund.refunded_at, Order.currency)
        .order_by(Refund.refunded_at, Order.currency)
    )
    for row in session.execute(refund_statement):
        key = (_local_date(row.refunded_at, timezone), row.currency)
        prior_sales, prior_units, prior_orders, prior_refunds = daily.get(
            key, (Decimal("0.00"), 0, 0, Decimal("0.00"))
        )
        daily[key] = (
            prior_sales,
            prior_units,
            prior_orders,
            prior_refunds + row.refunds,
        )
    points = [
        SalesTrendPoint(
            date=day,
            currency=currency,
            refunds=refunds,
            net_sales=base_sales - refunds,
            units_sold=units_sold,
            orders_count=orders_count,
        )
        for (day, currency), (base_sales, units_sold, orders_count, refunds) in sorted(daily.items())
    ]
    return SalesTrendResponse(start_date=start_date, end_date=end_date, points=points)


def top_products(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
    limit: int,
) -> TopProductsResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    statement = (
        select(
            Product.id.label("product_id"),
            Product.sku.label("sku"),
            Product.name.label("product_name"),
            Product.category.label("category"),
            Order.currency.label("currency"),
            func.sum(OrderLine.quantity * OrderLine.unit_price - OrderLine.discount).label(
                "net_sales"
            ),
            func.sum(OrderLine.quantity).label("units_sold"),
            func.count(func.distinct(Order.id)).label("orders_count"),
        )
        .join(OrderLine, OrderLine.product_id == Product.id)
        .join(Order, Order.id == OrderLine.order_id)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .group_by(Product.id, Product.sku, Product.name, Product.category, Order.currency)
    )
    metrics_by_key: dict[tuple[str, str], dict[str, object]] = {}
    for row in session.execute(statement):
        key = (row.product_id, row.currency)
        metrics_by_key[key] = {
            "product_id": row.product_id,
            "sku": row.sku,
            "product_name": row.product_name,
            "category": row.category,
            "currency": row.currency,
            "refunds": Decimal("0.00"),
            "net_sales": Decimal(row.net_sales or 0),
            "units_sold": int(row.units_sold),
            "orders_count": int(row.orders_count),
        }

    refund_statement = (
        select(
            Product.id.label("product_id"),
            Product.sku.label("sku"),
            Product.name.label("product_name"),
            Product.category.label("category"),
            Order.currency.label("currency"),
            func.sum(RefundLine.refund_amount).label("refunds"),
        )
        .select_from(OrderLine)
        .join(RefundLine, RefundLine.order_line_id == OrderLine.id)
        .join(
            Refund,
            and_(Refund.id == RefundLine.refund_id, Refund.order_id == OrderLine.order_id),
        )
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(Store, Store.id == Refund.store_id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Refund.refunded_at >= _start_of_day(start_date, timezone),
            Refund.refunded_at < _end_exclusive(end_date, timezone),
            Refund.refunded_at <= now,
        )
        .group_by(Product.id, Product.sku, Product.name, Product.category, Order.currency)
    )
    for row in session.execute(refund_statement):
        key = (row.product_id, row.currency)
        metric = metrics_by_key.setdefault(
            key,
            {
                "product_id": row.product_id,
                "sku": row.sku,
                "product_name": row.product_name,
                "category": row.category,
                "currency": row.currency,
                "refunds": Decimal("0.00"),
                "net_sales": Decimal("0.00"),
                "units_sold": 0,
                "orders_count": 0,
            },
        )
        metric["refunds"] = Decimal(metric["refunds"]) + Decimal(row.refunds or 0)
        metric["net_sales"] = Decimal(metric["net_sales"]) - Decimal(row.refunds or 0)

    grouped: dict[str, list[TopProductMetric]] = {}
    for values in metrics_by_key.values():
        metric = TopProductMetric.model_validate(values)
        grouped.setdefault(metric.currency, []).append(metric)

    items = [
        metric
        for currency in sorted(grouped)
        for metric in sorted(
            grouped[currency], key=lambda item: (-item.net_sales, -item.units_sold, item.sku)
        )[:limit]
    ]
    return TopProductsResponse(
        start_date=start_date,
        end_date=end_date,
        limit_per_currency=limit,
        items=items,
    )


def inventory_health(
    session: Session,
    organization_id: str,
    as_of: date | None,
    lookback_days: int,
    low_stock_days: float,
) -> InventoryHealthResponse:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    latest_time = session.scalar(
        select(func.max(InventorySnapshot.observed_at))
        .join(Store, Store.id == InventorySnapshot.store_id)
        .where(
            Store.organization_id == organization_id,
            InventorySnapshot.observed_at <= now,
        )
    )
    today = datetime.now(timezone).date()
    effective_as_of = min(
        as_of or (_local_date(latest_time, timezone) if latest_time else today), today
    )
    cutoff = _end_exclusive(effective_as_of, timezone)

    latest_rows = (
        select(
            InventorySnapshot.store_id.label("store_id"),
            InventorySnapshot.product_id.label("product_id"),
            func.max(InventorySnapshot.observed_at).label("observed_at"),
        )
        .join(Store, Store.id == InventorySnapshot.store_id)
        .where(
            Store.organization_id == organization_id,
            InventorySnapshot.observed_at < cutoff,
            InventorySnapshot.observed_at <= now,
        )
        .group_by(InventorySnapshot.store_id, InventorySnapshot.product_id)
        .subquery()
    )
    snapshot_query = (
        select(InventorySnapshot, Store, Product)
        .join(
            latest_rows,
            and_(
                InventorySnapshot.store_id == latest_rows.c.store_id,
                InventorySnapshot.product_id == latest_rows.c.product_id,
                InventorySnapshot.observed_at == latest_rows.c.observed_at,
            ),
        )
        .join(Store, Store.id == InventorySnapshot.store_id)
        .join(Product, Product.id == InventorySnapshot.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
        )
        .order_by(Store.name, Product.sku)
    )
    snapshots = list(session.execute(snapshot_query))

    sales_start = _start_of_day(
        effective_as_of - timedelta(days=lookback_days - 1), timezone
    )
    sales_query = (
        select(
            Order.store_id,
            OrderLine.product_id,
            func.coalesce(func.sum(OrderLine.quantity), 0).label("units_sold"),
        )
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= sales_start,
            Order.placed_at < cutoff,
            Order.placed_at <= now,
        )
        .group_by(Order.store_id, OrderLine.product_id)
    )
    sold_by_pair = {
        (row.store_id, row.product_id): int(row.units_sold) for row in session.execute(sales_query)
    }

    items: list[InventoryItem] = []
    for snapshot, store, product in snapshots:
        units_sold = sold_by_pair.get((store.id, product.id), 0)
        snapshot_at = _as_utc(snapshot.observed_at)
        available = max(snapshot.on_hand - snapshot.reserved, 0)
        if available == 0:
            days_of_cover, item_status = 0.0, "out_of_stock"
        elif units_sold == 0:
            days_of_cover, item_status = None, "no_recent_demand"
        else:
            days_of_cover = round(available / (units_sold / lookback_days), 1)
            item_status = "low_stock" if days_of_cover <= low_stock_days else "healthy"

        items.append(
            InventoryItem(
                store_id=store.id,
                store_name=store.name,
                product_id=product.id,
                sku=product.sku,
                product_name=product.name,
                snapshot_at=snapshot_at,
                on_hand=snapshot.on_hand,
                reserved=snapshot.reserved,
                incoming=snapshot.incoming,
                available_units=available,
                units_sold_in_window=units_sold,
                days_of_cover=days_of_cover,
                status=item_status,
            )
        )

    return InventoryHealthResponse(
        as_of=effective_as_of,
        lookback_days=lookback_days,
        low_stock_days=low_stock_days,
        definition=INVENTORY_DEFINITION,
        items=items,
    )
