from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return str(uuid4())


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_organizations_slug"),
        CheckConstraint("data_mode in ('demo', 'live')", name="ck_organizations_data_mode"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    data_mode: Mapped[str] = mapped_column(
        String(10), nullable=False, default="live", server_default="live"
    )
    reporting_timezone: Mapped[str | None] = mapped_column(String(80))
    business_type: Mapped[str | None] = mapped_column(String(40))
    industry: Mapped[str | None] = mapped_column(String(80))
    country_code: Mapped[str | None] = mapped_column(String(2))
    website_url: Mapped[str | None] = mapped_column(String(255))
    business_size: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint(
            "role in ('owner', 'admin', 'analyst', 'viewer')", name="ck_memberships_role"
        ),
    )

    user_subject: Mapped[str] = mapped_column(String(200), primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)


class WorkspaceInvitation(Base):
    __tablename__ = "workspace_invitations"
    __table_args__ = (
        CheckConstraint(
            "role in ('admin', 'analyst', 'viewer')", name="ck_workspace_invitation_role"
        ),
        Index(
            "ix_workspace_invitation_org_status",
            "organization_id",
            "accepted_at",
            "revoked_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_by: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[str | None] = mapped_column(String(200))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(200))


class User(Base):
    """Native CommerceOS account; OIDC subjects remain valid without a local user row."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("length(email) > 3", name="ck_users_email_nonempty"),
        CheckConstraint("length(full_name) > 0", name="ck_users_full_name_nonempty"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    terms_accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AccountSession(Base):
    __tablename__ = "account_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_account_sessions_token_hash"),
        Index("ix_account_sessions_user_expires", "user_id", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthRateLimitBucket(Base):
    __tablename__ = "auth_rate_limit_buckets"
    __table_args__ = (
        CheckConstraint("attempts > 0", name="ck_auth_rate_limit_attempts_positive"),
        Index("ix_auth_rate_limit_window", "window_started_at"),
    )

    bucket_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(nullable=False)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_stores_organization_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    timezone: Mapped[str] = mapped_column(String(80), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("organization_id", "sku", name="uq_products_organization_sku"),
        CheckConstraint("unit_cost >= 0", name="ck_products_unit_cost_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("store_id", "external_ref", name="uq_orders_store_external_ref"),
        CheckConstraint("status in ('completed', 'cancelled')", name="ck_orders_status"),
        Index("ix_orders_store_placed_at", "store_id", "placed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[str | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("order_id", "product_id", name="uq_order_lines_order_product"),
        CheckConstraint("quantity > 0", name="ck_order_lines_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_order_lines_unit_price_nonnegative"),
        CheckConstraint("discount >= 0", name="ck_order_lines_discount_nonnegative"),
        CheckConstraint("unit_cost_at_sale >= 0", name="ck_order_lines_cost_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit_cost_at_sale: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class InventorySnapshot(Base):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "store_id", "product_id", "observed_at", name="uq_inventory_store_product_time"
        ),
        CheckConstraint("on_hand >= 0", name="ck_inventory_on_hand_nonnegative"),
        CheckConstraint("reserved >= 0", name="ck_inventory_reserved_nonnegative"),
        CheckConstraint("incoming >= 0", name="ck_inventory_incoming_nonnegative"),
        Index("ix_inventory_store_product_time", "store_id", "product_id", "observed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    incoming: Mapped[int] = mapped_column(Integer, nullable=False)


class AgentRunAudit(Base):
    __tablename__ = "agent_run_audits"
    __table_args__ = (
        CheckConstraint(
            "outcome in ('running', 'succeeded', 'failed')",
            name="ck_agent_run_audit_outcome",
        ),
        CheckConstraint("question_chars >= 1", name="ck_agent_run_question_chars_positive"),
        CheckConstraint("duration_ms >= 0", name="ck_agent_run_duration_nonnegative"),
        Index("ix_agent_run_audit_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    question_chars: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    tool_names: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    tool_audit_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentConversation(Base):
    """A private-to-user conversation retained inside one organization."""

    __tablename__ = "agent_conversations"
    __table_args__ = (
        Index("ix_agent_conversation_owner_updated", "organization_id", "user_subject", "updated_at"),
        CheckConstraint("length(trim(title)) > 0", name="ck_agent_conversation_title_nonempty"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentConversationMessage(Base):
    __tablename__ = "agent_conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "position", name="uq_agent_message_position"),
        CheckConstraint("role in ('user', 'assistant')", name="ck_agent_message_role"),
        CheckConstraint("position >= 0", name="ck_agent_message_position_nonnegative"),
        CheckConstraint(
            "length(content) > 0 and length(content) <= 20000",
            name="ck_agent_message_content_length",
        ),
        Index("ix_agent_message_conversation_position", "conversation_id", "position"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("agent_conversations.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    agent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_run_audits.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ToolExecutionAudit(Base):
    __tablename__ = "tool_execution_audits"
    __table_args__ = (
        CheckConstraint(
            "outcome in ('succeeded', 'failed', 'denied')",
            name="ck_tool_audit_outcome",
        ),
        CheckConstraint("duration_ms >= 0", name="ck_tool_audit_duration_nonnegative"),
        Index("ix_tool_audit_organization_created", "organization_id", "created_at"),
        Index("ix_tool_audit_agent_run", "organization_id", "agent_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    input_arguments: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    result_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SalesImportBatch(Base):
    """Successful, tenant-scoped CSV imports; source content is represented by its hash only."""

    __tablename__ = "sales_import_batches"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "store_id", "source_sha256", name="uq_sales_import_source"
        ),
        CheckConstraint("input_rows > 0", name="ck_sales_import_input_rows_positive"),
        CheckConstraint("order_count > 0", name="ck_sales_import_order_count_positive"),
        CheckConstraint("line_count > 0", name="ck_sales_import_line_count_positive"),
        Index("ix_sales_import_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    order_count: Mapped[int] = mapped_column(Integer, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RefundImportBatch(Base):
    """Successful refund CSV imports; source content is represented by its hash only."""

    __tablename__ = "refund_import_batches"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "store_id", "source_sha256", name="uq_refund_import_source"
        ),
        CheckConstraint("input_rows > 0", name="ck_refund_import_input_rows_positive"),
        CheckConstraint("refund_count > 0", name="ck_refund_import_count_positive"),
        CheckConstraint("line_count > 0", name="ck_refund_import_lines_positive"),
        Index("ix_refund_import_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    refund_count: Mapped[int] = mapped_column(Integer, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        UniqueConstraint("store_id", "external_ref", name="uq_refunds_store_external_ref"),
        Index("ix_refunds_store_refunded_at", "store_id", "refunded_at"),
        Index("ix_refunds_order", "order_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    import_batch_id: Mapped[str] = mapped_column(
        ForeignKey("refund_import_batches.id", ondelete="RESTRICT"), nullable=False
    )
    external_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    refunded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RefundLine(Base):
    __tablename__ = "refund_lines"
    __table_args__ = (
        UniqueConstraint("refund_id", "order_line_id", name="uq_refund_line_order_line"),
        CheckConstraint("quantity > 0", name="ck_refund_line_quantity_positive"),
        CheckConstraint("restocked_quantity >= 0", name="ck_refund_line_restocked_nonnegative"),
        CheckConstraint(
            "restocked_quantity <= quantity", name="ck_refund_line_restocked_lte_quantity"
        ),
        CheckConstraint("refund_amount >= 0", name="ck_refund_line_amount_nonnegative"),
        Index("ix_refund_line_order_line", "order_line_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    refund_id: Mapped[str] = mapped_column(
        ForeignKey("refunds.id", ondelete="CASCADE"), nullable=False
    )
    order_line_id: Mapped[str] = mapped_column(
        ForeignKey("order_lines.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    restocked_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class ExpenseImportBatch(Base):
    """Audited, append-only source files containing organization expenses."""

    __tablename__ = "expense_import_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "source_sha256", name="uq_expense_import_source"),
        CheckConstraint("input_rows > 0", name="ck_expense_import_input_rows_positive"),
        CheckConstraint("expense_count > 0", name="ck_expense_import_count_positive"),
        Index("ix_expense_import_org_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    expense_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Expense(Base):
    """A source-recorded operating expense in the organization's ledger currency."""

    __tablename__ = "expenses"
    __table_args__ = (
        UniqueConstraint("organization_id", "external_ref", name="uq_expenses_org_external_ref"),
        CheckConstraint("amount != 0", name="ck_expenses_amount_nonzero"),
        CheckConstraint("length(currency) = 3", name="ck_expenses_currency_length"),
        CheckConstraint("currency = upper(currency)", name="ck_expenses_currency_uppercase"),
        CheckConstraint("length(trim(category)) > 0", name="ck_expenses_category_nonempty"),
        CheckConstraint("length(trim(external_ref)) > 0", name="ck_expenses_external_ref_nonempty"),
        Index("ix_expenses_org_incurred", "organization_id", "incurred_at"),
        Index("ix_expenses_org_category_currency", "organization_id", "category", "currency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    import_batch_id: Mapped[str] = mapped_column(
        ForeignKey("expense_import_batches.id", ondelete="RESTRICT"), nullable=False
    )
    external_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    incurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class Customer(Base):
    """Organization-scoped customer identity imported from a merchant's source system."""

    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("organization_id", "external_ref", name="uq_customers_org_external_ref"),
        CheckConstraint("length(trim(name)) > 0", name="ck_customers_name_nonempty"),
        Index("ix_customers_organization_name", "organization_id", "name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_ref: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))


class CustomerImportBatch(Base):
    """Successful customer imports; source contents are represented by their digest only."""

    __tablename__ = "customer_import_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "source_sha256", name="uq_customer_import_source"),
        CheckConstraint("input_rows > 0", name="ck_customer_import_rows_positive"),
        CheckConstraint("customers_created >= 0", name="ck_customer_import_created_nonnegative"),
        CheckConstraint("customers_updated >= 0", name="ck_customer_import_updated_nonnegative"),
        Index("ix_customer_import_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    customers_created: Mapped[int] = mapped_column(Integer, nullable=False)
    customers_updated: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProductImportBatch(Base):
    """Successful product catalog CSV imports; the source file is represented by its hash only."""

    __tablename__ = "product_import_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "source_sha256", name="uq_product_import_source"),
        CheckConstraint("input_rows > 0", name="ck_product_import_input_rows_positive"),
        CheckConstraint("products_created >= 0", name="ck_product_import_created_nonnegative"),
        CheckConstraint("products_updated >= 0", name="ck_product_import_updated_nonnegative"),
        Index("ix_product_import_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    products_created: Mapped[int] = mapped_column(Integer, nullable=False)
    products_updated: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InventoryImportBatch(Base):
    """Successful, append-only inventory snapshot CSV imports."""

    __tablename__ = "inventory_import_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "store_id", "source_sha256", name="uq_inventory_import_source"),
        CheckConstraint("input_rows > 0", name="ck_inventory_import_input_rows_positive"),
        Index("ix_inventory_import_organization_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    input_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InventoryStocktakeAudit(Base):
    """An append-only human stock count tied to its resulting inventory snapshot."""

    __tablename__ = "inventory_stocktake_audits"
    __table_args__ = (
        UniqueConstraint("organization_id", "request_id", name="uq_inventory_stocktake_request"),
        UniqueConstraint("inventory_snapshot_id", name="uq_inventory_stocktake_snapshot"),
        CheckConstraint("length(trim(reason)) >= 5", name="ck_inventory_stocktake_reason_length"),
        CheckConstraint("counted_on_hand >= 0", name="ck_stocktake_on_hand_nonnegative"),
        CheckConstraint("counted_reserved >= 0", name="ck_stocktake_reserved_nonnegative"),
        CheckConstraint("counted_incoming >= 0", name="ck_stocktake_incoming_nonnegative"),
        Index("ix_inventory_stocktake_org_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    store_id: Mapped[str] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False)
    inventory_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("inventory_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    request_id: Mapped[str] = mapped_column(String(36), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    user_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    store_name: Mapped[str] = mapped_column(String(160), nullable=False)
    sku: Mapped[str] = mapped_column(String(80), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    previous_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("inventory_snapshots.id", ondelete="SET NULL")
    )
    previous_snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    previous_on_hand: Mapped[int | None] = mapped_column(Integer)
    previous_reserved: Mapped[int | None] = mapped_column(Integer)
    previous_incoming: Mapped[int | None] = mapped_column(Integer)
    counted_on_hand: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_incoming: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
