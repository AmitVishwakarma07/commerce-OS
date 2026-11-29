# CommerceOS architecture

## Product scope

CommerceOS helps commerce owners and analysts answer sales, gross-profit, and stock questions from one organization-scoped workspace. Its first release accepts catalog, sales, and inventory CSVs, calculates metrics deterministically, and offers a bounded read-only analyst for natural-language questions.

The MVP does not connect to marketplaces or payment systems. Advertising, operating expenses, customer and review data, support cases, returns, refunds, forecasting, RAG, autonomous actions, and multi-agent orchestration remain future work. These are deliberately excluded until their source data, definitions, and approval rules are concrete.

## Runtime architecture

```mermaid
flowchart LR
  Browser[React and TypeScript] -->|same-origin HTTPS/API| Proxy[Nginx]
  Proxy -->|/api routes| API[FastAPI modular monolith]
  API --> Identity[Identity and membership]
  API --> Imports[Owner CSV imports]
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
| `api/identity.py`, `auth.py` | Resolve organization memberships and roles from authenticated identity plus database membership. |
| `api/imports.py`, `services/*_import.py` | Owner/admin CSV preview/commit, strict validation, atomic writes, and tenant-scoped import history. |
| `api/inventory.py`, `services/stocktakes.py` | Owner/admin physical counts, append-only inventory snapshots, and actor/reason audit history. |
| `services/analytics.py`, `api/analytics.py` | Deterministic sales, gross-profit, product, coverage, and inventory calculations. |
| `tools/registry.py`, `tools/contracts.py` | Typed allowlist, validated arguments, role checks, result summaries, and tool audit records. |
| `agents/analyst.py`, `agents/provider.py` | Single-turn provider orchestration; the model can request only registered read-only tools. |
| `evaluation/` | Fixed synthetic cases to measure tool selection, arguments, latency, and execution outcome. |

An organization owns memberships, products, and stores. Stores own orders and inventory snapshots. Orders own line items; each line preserves unit cost at sale so later catalog edits do not rewrite gross-profit history. Inventory snapshots are append-only and unique per store, product, and observation time. CSV imports retain the source digest and audit metadata, not the uploaded file. A manual stocktake adds a linked audit record with the actor, reason, previous values, and new values; retries with the same request ID and payload return the original record.

## Deterministic business rules

- Net sales are completed line quantity multiplied by unit price, less line discount.
- Cost of goods sold uses the order line's captured unit cost multiplied by quantity; gross profit is net sales less that cost.
- Metrics stay grouped by currency. CommerceOS does not invent foreign-exchange rates.
- Available inventory is on-hand less reserved, floored at zero. Incoming inventory is reported separately.
- Days of cover uses completed units sold during the requested window and is not a forecast.
- Order and inventory dates are filtered and grouped in each organization's reporting time zone; timestamps remain stored in UTC. Definitions and known exclusions travel with API responses.

These calculations run in application code and SQLAlchemy queries, never in the language model.

## Analyst safety and auditability

An analyst request first obtains tenant-scoped data coverage, then gives the configured model a catalog of read-only tool definitions. Application code validates each proposed call, checks membership and organization scope, executes the selected analytics function, and enforces a four-call total budget. Arbitrary SQL and write tools are not exposed.

The provider is optional. Requests disable provider-side response storage. CommerceOS persists run metadata and tool audit records, including validated arguments, compact result summaries, stable outcomes, durations, and audit IDs. It does not store the original question or generated answer. The owner dashboard exposes those audit records. Use only data whose transfer to the configured provider has been reviewed.

No AI action or human-approval workflow is implemented in this MVP. If future versions can change business records, they must first create an explicit proposal, show its scope and risk, require an authorized human approval, execute through a narrow idempotent application service, and audit both approval and outcome. The model must never execute the action directly.

## Security boundaries

- Production and test API access uses native account sessions or RS256 OIDC tokens; role and tenant access come from database membership, not token role claims.
- Every analytics, import, stocktake, history, and tool query is scoped to the principal's organization. CSV writes and manual stocktakes require the owner or admin role; all four roles can read analytics and invoke read-only tools.
- CSV imports enforce size and row limits, strict schemas, business validation, atomic commits, and exact-file idempotence.
- Tool errors avoid storing malformed raw arguments. The analyst treats user and tool content as data rather than instructions.
- Local Compose binds published ports to loopback and defaults to the development identity. Do not expose that mode to an untrusted network.

## Validation and delivery

`pytest` covers service and API behavior, tenant boundaries, CSV failures, analytics, tool authorization/audits, OIDC validation, and analyst orchestration with a fake provider. CI runs Ruff and pytest, applies all migrations to PostgreSQL, invokes the seed twice to check idempotence, and independently lints/builds the frontend.

For a repeatable local stack, see the Docker Compose instructions in the root README. The stack runs PostgreSQL, one API container, and a static Nginx frontend; migration is a one-shot dependency before API startup. No queue, cache, vector database, or microservice split is needed for current workloads.

## Future roadmap

1. Validate with real operators and refine the CSV and metric definitions.
2. Add source integrations only when credentials, sync semantics, and reconciliation are defined.
3. Add returns, refunds, expenses, and advertising after modeling their accounting effects and source data.
4. Add forecasting or anomaly detection only with enough clean historical data and measurable evaluation criteria.
5. Add RAG only when users need answers grounded in business documents; keep retrieved text separate from trusted instructions.
6. Add proposed actions and approval only after explicit risk, permission, idempotency, and rollback design.
