import argparse
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.db import SessionLocal
from commerceos.models import (
    Customer,
    InventorySnapshot,
    Membership,
    Order,
    OrderLine,
    Organization,
    Product,
    Store,
)

PRODUCTS = (
    ("SKU-TEE-001", "Everyday Tee", "Apparel", Decimal("799.00"), Decimal("350.00")),
    ("SKU-MUG-001", "Ceramic Mug", "Home", Decimal("399.00"), Decimal("150.00")),
    ("SKU-TOTE-001", "Canvas Tote", "Accessories", Decimal("549.00"), Decimal("220.00")),
    ("SKU-LAMP-001", "Desk Lamp", "Home", Decimal("1499.00"), Decimal("780.00")),
)
DEMO_CUSTOMERS = (
    ("SYN-CUST-001", "Aarav Mehta (demo)", "aarav.demo@example.com"),
    ("SYN-CUST-002", "Anaya Iyer (demo)", "anaya.demo@example.com"),
    ("SYN-CUST-003", "Rohan Gupta (demo)", "rohan.demo@example.com"),
    ("SYN-CUST-004", "Diya Nair (demo)", "diya.demo@example.com"),
    ("SYN-CUST-005", "Kabir Shah (demo)", "kabir.demo@example.com"),
    ("SYN-CUST-006", "Isha Rao (demo)", "isha.demo@example.com"),
    ("SYN-CUST-007", "Vivaan Patel (demo)", "vivaan.demo@example.com"),
    ("SYN-CUST-008", "Mira Das (demo)", "mira.demo@example.com"),
)
DEMO_SLUG = "demo"
DEMO_USER = "local-owner"
DEMO_CURRENCY = "INR"
DEMO_TIMEZONE = "Asia/Kolkata"
DEMO_ZONE = ZoneInfo(DEMO_TIMEZONE)


def stable_id(key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"commerceos:{key}"))


def _ensure_demo_customers(session: Session, organization_id: str) -> list[Customer]:
    customers = []
    for external_ref, name, email in DEMO_CUSTOMERS:
        customer = session.scalar(
            select(Customer).where(
                Customer.organization_id == organization_id,
                Customer.external_ref == external_ref,
            )
        )
        if customer is None:
            customer = Customer(
                id=stable_id(f"customer:demo:{external_ref}"),
                organization_id=organization_id,
                external_ref=external_ref,
                name=name,
                email=email,
            )
            session.add(customer)
        customers.append(customer)
    session.flush()
    return customers


def _link_demo_orders(session: Session, organization_id: str, customers: list[Customer]) -> None:
    orders = session.scalars(
        select(Order)
        .join(Store)
        .where(Store.organization_id == organization_id, Order.external_ref.like("SYN-%"))
        .order_by(Order.placed_at, Order.id)
    ).all()
    synthetic_orders = []
    for order in orders:
        placed_at = order.placed_at
        if placed_at.tzinfo is None or placed_at.utcoffset() is None:
            placed_at = placed_at.replace(tzinfo=UTC)
        order_day = placed_at.astimezone(DEMO_ZONE).date()
        if (
            order.id == stable_id(f"order:{order_day.isoformat()}")
            and order.external_ref == f"SYN-{order_day:%Y%m%d}"
        ):
            synthetic_orders.append(order)
    customer_ids = {customer.id for customer in customers}
    for index, order in enumerate(synthetic_orders):
        if order.customer_id is None or order.customer_id in customer_ids:
            order.customer_id = customers[index % len(customers)].id


def seed_synthetic_data(
    session: Session,
    *,
    end_date: date | None = None,
    days: int = 90,
) -> dict[str, str | int | bool]:
    if days < 1 or days > 730:
        raise ValueError("days must be between 1 and 730")

    existing = session.scalar(select(Organization).where(Organization.slug == DEMO_SLUG))
    if existing is not None:
        customers = _ensure_demo_customers(session, existing.id)
        _link_demo_orders(session, existing.id, customers)
        session.flush()
        order_count = (
            session.scalar(
                select(func.count())
                .select_from(Order)
                .join(Store)
                .where(Store.organization_id == existing.id)
            )
            or 0
        )
        return {"created": False, "organization_id": existing.id, "orders": order_count}

    end_date = end_date or datetime.now(DEMO_ZONE).date()
    first_day = end_date - timedelta(days=days - 1)
    organization = Organization(
        id=stable_id("organization:demo"),
        slug=DEMO_SLUG,
        name="CommerceOS Demo Shop",
        data_mode="demo",
        reporting_timezone=DEMO_TIMEZONE,
        created_at=datetime.combine(first_day, time.min, tzinfo=UTC),
    )
    store = Store(
        id=stable_id("store:demo:main"),
        organization_id=organization.id,
        name="Demo Store",
        timezone=DEMO_TIMEZONE,
        currency=DEMO_CURRENCY,
    )
    products = [
        Product(
            id=stable_id(f"product:{sku}"),
            organization_id=organization.id,
            sku=sku,
            name=name,
            category=category,
            unit_cost=cost,
        )
        for sku, name, category, _price, cost in PRODUCTS
    ]
    customers = [
        Customer(
            id=stable_id(f"customer:demo:{external_ref}"),
            organization_id=organization.id,
            external_ref=external_ref,
            name=name,
            email=email,
        )
        for external_ref, name, email in DEMO_CUSTOMERS
    ]
    session.add(organization)
    session.add(Membership(user_subject=DEMO_USER, organization_id=organization.id, role="owner"))
    session.add(store)
    session.add_all(products)
    session.add_all(customers)
    session.flush()

    on_hand = [110 + index * 20 for index in range(len(products))]
    for day_index in range(days):
        order_day = first_day + timedelta(days=day_index)
        order_id = stable_id(f"order:{order_day.isoformat()}")
        order_status = "cancelled" if day_index % 23 == 0 else "completed"
        order = Order(
            id=order_id,
            store_id=store.id,
            external_ref=f"SYN-{order_day.strftime('%Y%m%d')}",
            placed_at=datetime.combine(
                order_day, time(hour=12 + day_index % 8), tzinfo=DEMO_ZONE
            ).astimezone(UTC),
            status=order_status,
            currency=DEMO_CURRENCY,
            customer_id=customers[day_index % len(customers)].id,
        )
        session.add(order)

        quantities = [0] * len(products)
        for product_index, (sku, _name, _category, price, cost) in enumerate(PRODUCTS):
            if (day_index + product_index) % 5 == 0:
                continue
            quantity = 1 + ((day_index * (product_index + 1) + product_index) % 3)
            quantities[product_index] = quantity
            line_total = price * quantity
            discount = (
                (line_total * Decimal("0.05")).quantize(Decimal("0.01"))
                if day_index % 7 == 0
                else Decimal("0.00")
            )
            session.add(
                OrderLine(
                    id=stable_id(f"line:{order_day.isoformat()}:{sku}"),
                    order_id=order_id,
                    product_id=products[product_index].id,
                    quantity=quantity,
                    unit_price=price,
                    discount=discount,
                    unit_cost_at_sale=cost,
                )
            )

        if order_status == "completed":
            for product_index, quantity in enumerate(quantities):
                on_hand[product_index] = max(on_hand[product_index] - quantity, 0)

        observed_at = datetime.combine(order_day, time(23, 59), tzinfo=DEMO_ZONE).astimezone(UTC)
        for product_index, product in enumerate(products):
            if on_hand[product_index] < 45:
                on_hand[product_index] += 80
            session.add(
                InventorySnapshot(
                    id=stable_id(f"inventory:{order_day.isoformat()}:{product.sku}"),
                    store_id=store.id,
                    product_id=product.id,
                    observed_at=observed_at,
                    on_hand=on_hand[product_index],
                    reserved=0,
                    incoming=20 if (day_index + product_index) % 19 == 0 else 0,
                )
            )

    session.flush()
    return {"created": True, "organization_id": organization.id, "orders": days}


def main() -> None:
    parser = argparse.ArgumentParser(description="Insert deterministic CommerceOS demo data.")
    parser.add_argument("--end-date", type=date.fromisoformat)
    parser.add_argument("--days", type=int, default=90)
    args = parser.parse_args()

    with SessionLocal.begin() as session:
        result = seed_synthetic_data(session, end_date=args.end_date, days=args.days)
    print(result)


if __name__ == "__main__":
    main()
