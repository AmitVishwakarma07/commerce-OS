# CommerceOS architecture

## Product scope

CommerceOS helps commerce owners and analysts answer sales, gross-profit, stock, and customer-history questions from one organization-scoped workspace. It accepts catalog, customer, sales, and inventory CSVs, calculates metrics deterministically, and offers a bounded read-only analyst for natural-language questions.

The MVP does not connect to marketplaces or payment systems. Refunds can be imported as an auditable ledger against completed order lines, and source-recorded operating expenses can be imported at organization level. Automatic return authorization, payment-provider actions, advertising attribution, reviews, support cases, predictive forecasting, RAG, autonomous actions, and multi-agent orchestration remain future work. Customer intelligence is descriptive only and uses imported customer and order links; it does not predict lifetime value or infer customer attributes.

## Runtime architecture

```mermaid
flowchart LR
  Browser[React and TypeScript] -->|same-origin HTTPS/API| Proxy[Nginx]
  Proxy -->|/api routes| API[FastAPI modular monolith]
  API --> Identity[Identity and membership]
  API --> Team[Workspace membership and invitations]
  API --> Imports[Owner CSV imports]
  API --> Customers[Customer directory and history]
  API --> Stocktakes[Audited stocktakes]
  API --> Analytics[Deterministic analytics services]
  API --> Tools[Allowlisted read-only tools]
  Tools --> Analytics
  API --> DB[(PostgreSQL or local SQLite)]
  Analyst[Commerce Analyst] --> Tools
  Analyst -. optional provider call .-> LLM[OpenAI Responses API]
  Seed[Deterministic synthetic seed] --> DB
```

The API is a modular monolith. FastAPI routes handle HTTP concerns; services own validation, transactions, and calculations; SQLAlchemy models and Alembic migrations define persistence. Nginx serves the built single-page application and proxies API requests to the same origin. PostgreSQL is the containerized runtime database; SQLite remains the no-setup local and automated-test option.

## Modules and data boundaries

| Module | Responsibility |
| --- | --- |
| `api/identity.py`, `auth.py` | Resolve organization memberships and roles; owner-only updates for workspace name and reporting time zone. |
| `api/team.py`, `WorkspaceInvitation` | Organization-scoped member/role management and expiring single-use invitations tied to verified native account email. |
| `api/imports.py`, `services/*_import.py` | Owner/admin CSV preview/commit, strict validation, atomic writes, and tenant-scoped import history. |
| `services/refund_import.py`, `services/refund_export.py` | Owner/admin refund CSV imports, order-line validation, append-only ledger history, and line-level exports. |
| `services/expense_import.py`, `services/expense_export.py` | Owner/admin source-recorded expense imports, audit history, and tenant-scoped exports. |
| `api/customers.py`, `services/customers.py` | Owner/admin customer directory, customer CSV upserts, linked order history, and currency-aware historical metrics. |
| `api/inventory.py`, `services/stocktakes.py` | Owner/admin physical counts, append-only inventory snapshots, and actor/reason audit history. |
| `services/analytics.py`, `api/analytics.py` | Deterministic sales, gross-profit, product, coverage, and inventory calculations. |
| `tools/registry.py`, `tools/contracts.py` | Typed allowlist, validated arguments, role checks, result summaries, and tool audit records. |
| `agents/analyst.py`, `agents/provider.py`, `services/analyst_conversations.py` | Bounded analyst orchestration, user-owned conversation storage, and allowlisted read-only follow-ups. |
| `evaluation/` | Fixed synthetic cases to measure tool selection, arguments, latency, and execution outcome. |

An organization owns memberships, invitations, products, customers, and stores. Invitation rows retain the normalized recipient email, assigned role, inviter, expiry, and acceptance/revocation attribution; only the hash of the single-use token is persisted. Accepting an invitation creates membership only after the signed-in native account's verified email matches the recipient. The owner role is not assignable by invitation, and only the owner can manage administrators. Customers use a tenant-unique external reference from the merchant's source system. Orders can optionally reference one organization customer; older order imports can remain unlinked. Stores own orders and inventory snapshots. Orders own line items; each line preserves unit cost at sale so later catalog edits do not rewrite gross-profit history. Inventory snapshots are append-only and unique per store, product, and observation time. CSV imports retain the source digest and audit metadata, not the uploaded file. A manual stocktake adds a linked audit record with the actor, reason, previous values, and new values; retries with the same request ID and payload return the original record.

## Deterministic business rules

- Gross sales are completed line quantity multiplied by unit price. Net sales subtract line discounts and merchandise refunds on the refund processing date; refund amounts exclude tax and shipping.
- Cost of goods sold uses the order line's captured unit cost multiplied by quantity. Only explicitly restocked refund quantities reverse that captured cost; gross profit is net sales less adjusted cost of goods sold.
- Refund imports cannot exceed each completed order line's sold quantity or discounted line value. They do not mutate inventory: inventory counts remain authoritative, and refunded/restocked quantities are surfaced separately from gross sales units and orders.
- Operating profit equals gross profit less source-recorded expenses grouped by incurred date and currency. Expenses are organization-level; CommerceOS does not estimate unentered amounts, spread a payment across periods, or allocate costs to products or stores.
- Metrics stay grouped by currency. CommerceOS does not invent foreign-exchange rates.
- Customer spend includes completed linked orders and remains grouped by currency. Recency is descriptive: recent (at most 30 days), cooling (31–90 days), or dormant (over 90 days), using the workspace reporting timezone. No score is presented as predictive lifetime value.
- Available inventory is on-hand less reserved, floored at zero. Incoming inventory is reported separately.
- Days of cover uses completed units sold during the requested window and is not a forecast.
- Order, refund, expense, and inventory dates are filtered and grouped in each organization's reporting time zone; timestamps remain stored in UTC. Definitions and known exclusions travel with API responses.

These calculations run in application code and SQLAlchemy queries, never in the language model.

## Analyst safety and auditability

An analyst request first obtains tenant-scoped data coverage, then gives the configured model a catalog of read-only tool definitions. Application code validates each proposed call, checks membership and organization scope, executes the selected analytics function, and enforces a four-call total budget. Arbitrary SQL and write tools are not exposed.

The provider is optional. Requests disable provider-side response storage. CommerceOS persists run metadata and tool audit records, including validated arguments, compact result summaries, stable outcomes, durations, and audit IDs. Successful question and answer messages are stored separately in a conversation private to the creating user and organization; the owner audit view does not expose message text. Each thread keeps at most 100 messages, and follow-ups include no more than the latest 12 messages or 12,000 characters. A user can delete a thread and its messages while run and tool metadata remains for audit. Use only data whose transfer to the configured provider and retention in the CommerceOS database have been reviewed.

No AI action or human-approval workflow is implemented in this MVP. If future versions can change business records, they must first create an explicit proposal, show its scope and risk, require an authorized human approval, execute through a narrow idempotent application service, and audit both approval and outcome. The model must never execute the action directly.

## Security boundaries

- Production and test API access uses native account sessions or RS256 OIDC tokens; role and tenant access come from database membership, not token role claims.
- Every analytics, customer, import, stocktake, history, and tool query is scoped to the principal's organization. Customer PII, customer profiles, CSV writes, and manual stocktakes require the owner or admin role; all four roles can read aggregate sales analytics and invoke read-only tools.
- Customer names and email addresses are not included in Commerce Analyst tools or provider requests.
- Analyst conversations are scoped to both organization and creating user. Conversation reads, follow-ups, and deletion verify both boundaries; successful messages can be removed by their owner.
- CSV imports enforce size and row limits, strict schemas, business validation, atomic commits, and exact-file idempotence.
- Workspace preferences are owner-only. Reporting time zones must be valid IANA names and affect date grouping without rewriting stored UTC timestamps.
- Tool errors avoid storing malformed raw arguments. The analyst treats user and tool content as data rather than instructions.
- Local Compose binds published ports to loopback and defaults to the development identity. Do not expose that mode to an untrusted network.

## Validation and delivery

`pytest` covers service and API behavior, tenant boundaries, CSV failures, analytics, tool authorization/audits, OIDC validation, and analyst orchestration with a fake provider. CI runs Ruff and pytest, applies all migrations to PostgreSQL, invokes the seed twice to check idempotence, and independently lints/builds the frontend.

For a repeatable local stack, see the Docker Compose instructions in the root README. The stack runs PostgreSQL, one API container, and a static Nginx frontend; migration is a one-shot dependency before API startup. No queue, cache, vector database, or microservice split is needed for current workloads.

## Future roadmap

1. Validate catalog, customer, sales, stock, team, and reporting preferences with operators; refine the workflows from observed feedback.
2. Add source integrations only when credentials, sync semantics, and reconciliation are defined.
3. Add advertising attribution after defining source data and cost semantics; connect returns workflows only after defining authorization and inventory reconciliation.
4. Add forecasting or anomaly detection only with enough clean historical data and measurable evaluation criteria.
5. Add RAG only when users need answers grounded in business documents; keep retrieved text separate from trusted instructions.
6. Add proposed actions and approval only after explicit risk, permission, idempotency, and rollback design.
