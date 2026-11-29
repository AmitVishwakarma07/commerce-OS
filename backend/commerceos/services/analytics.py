from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from commerceos.models import InventorySnapshot, Order, OrderLine, Organization, Product, Store
from commerceos.schemas import (
    AnalyticsCoverageResponse,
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
    "line discounts. Tax, shipping, refunds, and operating expenses are excluded."
)
PROFIT_DEFINITION = (
    "Gross profit equals net sales less cost of goods sold using each order line's cost snapshot "
    "at sale. Gross margin is gross profit divided by positive net sales. Excludes tax, shipping, "
    "refunds, advertising, and operating expenses. Results are grouped by order currency; cost "
    "snapshots are assumed to use that same currency, with no FX conversion."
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
    metrics = [SalesCurrencyMetric.model_validate(row._mapping) for row in session.execute(totals)]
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
    metrics: list[ProfitCurrencyMetric] = []
    for row in session.execute(statement):
        net_sales = row.net_sales
        cogs = row.cost_of_goods_sold
        gross_profit = net_sales - cogs
        metrics.append(
            ProfitCurrencyMetric(
                currency=row.currency,
                net_sales=net_sales,
                cost_of_goods_sold=cogs,
                gross_profit=gross_profit,
                gross_margin_pct=_gross_margin_pct(gross_profit, net_sales),
                units_sold=row.units_sold,
                orders_count=row.orders_count,
            )
        )
    return ProfitAnalyticsResponse(
        start_date=start_date,
        end_date=end_date,
        definition=PROFIT_DEFINITION,
        metrics_by_currency=metrics,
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
    daily: dict[tuple[date, str], tuple[Decimal, Decimal]] = {}
    for row in session.execute(statement):
        key = (_local_date(row.placed_at, timezone), row.currency)
        prior_sales, prior_cogs = daily.get(key, (Decimal("0.00"), Decimal("0.00")))
        daily[key] = (prior_sales + row.net_sales, prior_cogs + row.cost_of_goods_sold)
    points: list[ProfitTrendPoint] = []
    for (day, currency), (net_sales, cogs) in sorted(daily.items()):
        gross_profit = net_sales - cogs
        points.append(
            ProfitTrendPoint(
                date=day,
                currency=currency,
                net_sales=net_sales,
                cost_of_goods_sold=cogs,
                gross_profit=gross_profit,
                gross_margin_pct=_gross_margin_pct(gross_profit, net_sales),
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
    inventory_latest = session.scalar(
        select(func.max(InventorySnapshot.observed_at))
        .join(Store, Store.id == InventorySnapshot.store_id)
        .where(
            Store.organization_id == organization_id,
            InventorySnapshot.observed_at <= now,
        )
    )
    currencies = session.scalars(
        select(Order.currency)
        .join(Store, Store.id == Order.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at <= now,
        )
        .distinct()
        .order_by(Order.currency)
    ).all()
    return AnalyticsCoverageResponse(
        sales_start_date=_local_date(sales_bounds[0], timezone) if sales_bounds[0] else None,
        sales_end_date=_local_date(sales_bounds[1], timezone) if sales_bounds[1] else None,
        inventory_as_of=_local_date(inventory_latest, timezone) if inventory_latest else None,
        currencies=list(currencies),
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
    daily: dict[tuple[date, str], tuple[Decimal, int, int]] = {}
    for row in session.execute(statement):
        key = (_local_date(row.placed_at, timezone), row.currency)
        prior_sales, prior_units, prior_orders = daily.get(
            key, (Decimal("0.00"), 0, 0)
        )
        daily[key] = (
            prior_sales + row.net_sales,
            prior_units + row.units_sold,
            prior_orders + row.orders_count,
        )
    points = [
        SalesTrendPoint(
            date=day,
            currency=currency,
            net_sales=net_sales,
            units_sold=units_sold,
            orders_count=orders_count,
        )
        for (day, currency), (net_sales, units_sold, orders_count) in sorted(daily.items())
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
    grouped: dict[str, list[TopProductMetric]] = {}
    for row in session.execute(statement):
        metric = TopProductMetric.model_validate(row._mapping)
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
