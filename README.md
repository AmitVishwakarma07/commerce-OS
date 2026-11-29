# CommerceOS

CommerceOS is a portfolio project for commerce operations and intelligence. It is a modular monolith with a FastAPI backend, SQLAlchemy/PostgreSQL persistence, and a React/TypeScript frontend. It ships with deterministic synthetic data and supports owner-managed product, sales, and inventory CSV imports. Its bounded Commerce Analyst can optionally use an OpenAI model to explain results from read-only analytics tools. There is no external commerce integration.

See [the architecture guide](docs/architecture.md) for the current MVP boundaries, module responsibilities, data rules, AI safety limits, and deferred roadmap.

## Local setup

Requires Python 3.13, Node.js 20.19+ (or 22.12+), and npm. In PowerShell, from the repository root, set up the backend:

    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -e ".[dev]"
    Copy-Item .env.example .env
    alembic upgrade head
    python -m commerceos.seed
    uvicorn commerceos.main:app --app-dir backend --reload --host 127.0.0.1

In a second terminal, start the frontend:

    cd frontend
    npm.cmd install
    npm.cmd run dev

Open the URL printed by Vite. Its development proxy forwards `/api` requests to the local backend on port 8000.

The default database is SQLite so the project runs without a database server. Set COMMERCEOS_DATABASE_URL to a PostgreSQL SQLAlchemy URL to use PostgreSQL; the psycopg driver is included. SQLite is used for automated tests. Do not commit `.env` or database files.

## Run the full stack with Docker Compose

Requires Docker Engine with the Compose V2 plugin. This local stack runs PostgreSQL, the FastAPI modular monolith, and the built React application behind Nginx. The database stays on the private Compose network; the frontend and API ports bind to `127.0.0.1`. The default identity is for local development only.

In PowerShell, from the repository root:

    Copy-Item .env.example .env
    # Set COMMERCEOS_DB_PASSWORD in .env to a URL-safe local password.
    docker compose up --build -d
    docker compose exec api python -m commerceos.seed

Open `http://127.0.0.1:8080`; API docs are at `http://127.0.0.1:8000/docs`. Compose applies Alembic migrations before starting the API. The seed command is separate and idempotent. Set OIDC values in `.env` before building the frontend if you want to try browser sign-in; changing VITE OIDC values requires rebuilding the frontend image.

The container excludes the optional OpenAI SDK by default. To use the analyst with Compose, set `COMMERCEOS_DOCKER_ENABLE_AI=true` and `COMMERCEOS_OPENAI_API_KEY` in `.env`, then rebuild with `docker compose up --build -d`.

`docker compose down` stops the stack and keeps the database volume. `docker compose down --volumes` also deletes the local PostgreSQL data. The sample database password and development identity are for local use; configure real credentials and production OIDC before deploying outside localhost.

The synthetic seed is deterministic and insert-once. It creates 90 days ending on 2025-03-31 by default; the dashboard reads available date coverage and selects the latest 30 days. Repeat seed runs detect the existing demo organization and do not duplicate or overwrite its data. Use `--end-date YYYY-MM-DD` and `--days N` against a fresh database to choose a different period.

## Phase 3: safe analytics tools

The API exposes seven typed, read-only tools backed by the same deterministic analytics services as the dashboard. They are available to owner and analyst memberships. Each tool invocation that reaches the registry, including calls rejected for an unknown tool, invalid arguments, or role, writes a tenant-scoped audit record. Audit records contain validated arguments, a compact result summary, outcome, duration, and a stable error code; malformed or unknown tool requests do not store their raw arguments. Owners can list the latest audit records for their organization.

- `GET /api/v1/assistant/tools` lists the caller's available tool definitions and JSON input schemas.
- `POST /api/v1/assistant/tools/{tool_name}/invoke` runs one allowlisted tool. Provide an `arguments` object in the JSON body.
- `GET /api/v1/assistant/tool-audits?limit=50` lists recent organization audit records for owners.

For example, with the local development identity configured in `.env`, invoke a sales summary from PowerShell:

    Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/assistant/tools/sales_summary/invoke -ContentType 'application/json' -Body '{"arguments":{"start_date":"2025-03-01","end_date":"2025-03-31"}}'

This milestone does not connect an LLM or external provider. An orchestration layer can later consume the typed catalog, while tool allowlisting, role checks, tenant scoping, and business calculations remain in application code. There is no SQL execution tool.

## Phase 4: bounded Commerce Analyst

The dashboard includes a single-turn Commerce Analyst backed by the OpenAI Responses API. Before asking the model, the backend records and supplies the organization's available sales dates, inventory date, and currencies. The model can call only the registered read-only analytics functions; application code validates and executes every call, enforces a four-call total budget including the coverage preflight, and keeps all business calculations deterministic. There is no multi-agent framework, persistent chat history, RAG, or write action.

To enable it, run `pip install -e ".[dev,ai]"` from the repository root, then put an API key in `.env` as `COMMERCEOS_OPENAI_API_KEY` and restart the backend. `COMMERCEOS_OPENAI_MODEL` selects the model (default `gpt-5.5`). Without the SDK and key, the dashboard and analytics API still run, and an analyst request returns a clear not-configured response.

Prompts and the analytics results needed for an answer are sent to the configured provider. CommerceOS disables provider-side response storage and does not persist the question or answer. It stores run metadata and each tool's validated arguments, compact result summary, outcome, and audit ID. Use synthetic data unless you have reviewed your provider's data handling for the information you plan to send.

- `POST /api/v1/assistant/ask` accepts `{"question":"Summarize sales from 2025-03-01 to 2025-03-31"}`.
- `GET /api/v1/assistant/agent-runs?limit=50` lists tenant-scoped run metadata for owners.
- `GET /api/v1/assistant/tool-audits?limit=50` lists tenant-scoped tool invocation records for owners.

Owners can inspect recent analyst runs and tool calls in the dashboard's Analyst audit trail. It shows run outcomes, model and timing metadata, validated tool inputs, compact result summaries, and links between run and tool audit IDs. It does not retain or display the question or answer text.

## Phase 5: gross profitability

Profit analytics use each order line's cost snapshot at sale: gross profit is net sales less cost of goods sold, and gross margin is gross profit divided by positive net sales. Results stay separated by order currency, with no FX conversion; cost snapshots are assumed to use that same currency. This is not net or operating profit; expenses, advertising, tax, shipping, and refunds are not modeled.

## Phase 6: analyst evaluation

Run `python -m commerceos.evaluation` from the repository root after the local database is migrated and seeded and the optional AI SDK/key are configured. It sends four fixed synthetic-data questions to the selected model and reports tool-selection accuracy, argument accuracy, and average duration. Running it makes live provider requests that may incur API charges; each case creates the normal agent and tool audit rows. The report does not grade prose or financial correctness, so review answers separately; the automated test suite uses a fake provider and never makes live model calls.

## Analytics API

- `GET /healthz/live` and `GET /healthz/ready`
- `GET /api/v1/analytics/coverage`
- `GET /api/v1/analytics/sales?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/sales/trend?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/profit?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/profit/trend?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/products/top?start_date=2025-03-01&end_date=2025-03-31&limit=5`
- `GET /api/v1/analytics/inventory/health?as_of=2025-03-31&lookback_days=30`

Net sales means line item price times quantity minus line discount for completed orders. Tax, shipping, refunds, and operating expenses are not modeled. Inventory availability is on-hand less reserved; days of cover uses completed units sold during the requested lookback window. Incoming stock is reported but not counted as available. Dates are UTC, and the seven-day low-stock threshold is included in the response.

## Identity and tenant access

In `development`, the API uses the fixed `COMMERCEOS_DEVELOPMENT_USER` identity and resolves its role through the seeded membership for `COMMERCEOS_DEVELOPMENT_ORGANIZATION`. The frontend lists that identity's organization membership and sends the selected organization ID with each tenant-scoped request. This is for local use only; do not expose the development server to an untrusted network.

In `test` and `production`, API requests require an OIDC access token signed with RS256. Configure `COMMERCEOS_AUTH_ISSUER`, `COMMERCEOS_AUTH_AUDIENCE`, and `COMMERCEOS_AUTH_JWKS_URL` with the values for the API's identity provider; issuer and JWKS URLs must use HTTPS. Requests send `Authorization: Bearer <access-token>` and `X-Organization-ID: <organization-id>`. CommerceOS validates the token signature, issuer, audience, and expiry, then obtains the role from the matching database membership. The browser loads the caller's organization memberships from `GET /api/v1/identity/organizations`; roles and organization access claims in tokens are ignored. Missing authentication configuration leaves non-development API authentication unavailable (503).

To enable browser sign-in, set the backend to `COMMERCEOS_ENVIRONMENT=production` and copy `frontend/.env.example` to `frontend/.env.local`; set `VITE_OIDC_AUTHORITY` and `VITE_OIDC_CLIENT_ID`. Register the frontend as a public OIDC client using Authorization Code with PKCE. Allow the redirect URI `http://localhost:5173/auth/callback` and post-logout URI `http://localhost:5173/`. Set `COMMERCEOS_AUTH_ISSUER` to the same issuer and set the API audience to match the access token's `aud` claim. If your provider supports the standard OAuth `resource` parameter, set `VITE_OIDC_API_RESOURCE` to the API resource identifier. Restart Vite after changing these values.

The frontend stores OIDC user state in browser session storage and keeps the selected organization for that tab session. It does not contain a client secret. The browser client attempts silent token renewal through the configured provider; configure a supported refresh-token or browser-session flow, or users will need to sign in again when access tokens expire. Production deployment should serve the frontend and API from the same origin or place them behind a same-origin reverse proxy. The OIDC provider must allow browser-based discovery and token requests from the frontend origin. Organization membership provisioning is currently an operator-managed database task; self-service invitations and role administration are not implemented. No database migration is required for this identity milestone.

## Owner catalog and sales CSV imports

Owners can load a product catalog before sales. Product CSV uses these columns:

```csv
sku,name,category,unit_cost
SKU-TEE-001,Everyday Tee,Apparel,350.00
```

The preview shows new SKUs and existing SKUs that will be updated. Each SKU may appear once per file; name, category, and unit cost must be valid, and unit cost must be nonnegative with at most two decimal places. Files are limited to 10 MiB and 20,000 rows. Commit creates or updates all rows atomically, with a tenant-scoped audit record and exact-file idempotence. Updating a product changes its current catalog name, category, and unit cost; historical order-line cost snapshots stay as imported.

The product import API exposes `GET /api/v1/imports/products/history`, `POST /api/v1/imports/products/preview`, and `POST /api/v1/imports/products/commit`. The POST body is raw CSV with `Content-Type: text/csv`. Run `alembic upgrade head` to create the import audit tables before using these imports.

Owners can import sales for a store in their organization from the dashboard. The import preview validates the complete file without writing orders. Commit revalidates the file, then creates all orders, lines, and an import audit record in one transaction. A failed validation or database conflict writes no sales rows. Recommitting the exact same file for the same store returns the prior result; it does not duplicate orders.

The UTF-8 CSV must use these columns:

```csv
order_ref,placed_at,status,currency,sku,quantity,unit_price,discount,unit_cost_at_sale
POS-1001,2025-04-01T10:30:00+05:30,completed,INR,SKU-TEE-001,2,799.00,50.00,350.00
```

Each row is one order line. `unit_price` and `unit_cost_at_sale` are per-unit amounts; `discount` is the total discount for the line. Amounts allow at most two decimal places, and discount cannot exceed quantity multiplied by unit price. `placed_at` must include a timezone. The SKU must already exist in the selected organization, currency must match the store, and each order's rows must agree on date, status, and currency. Existing order references are rejected. Files are limited to 10 MiB and 20,000 rows. The original file and its name are not stored; the audit record stores its SHA-256 digest, row counts, store, importing subject, and timestamp. Inventory is not imported by this endpoint.

The owner-only import API exposes `GET /api/v1/imports/stores`, `GET /api/v1/imports/sales/history`, and `POST /api/v1/imports/sales/preview?store_id=...` / `POST /api/v1/imports/sales/commit?store_id=...`. The POST body is the raw CSV with `Content-Type: text/csv`.

Owners can also append inventory snapshots for a store in their organization. The UTF-8 CSV uses one timezone-aware observation time shared by every row:

```csv
observed_at,sku,on_hand,reserved,incoming
2025-04-15T18:30:00+05:30,SKU-TEE-001,45,5,20
```

SKUs must already exist in the organization, counts must be whole numbers from zero through 2,147,483,647, and each SKU may appear once in a file. The import appends only the SKUs present in the file; it does not infer zero stock for omitted SKUs or overwrite earlier snapshots. A store/SKU/time combination that already has a snapshot is rejected. Recommitting the same file for the same store is idempotent. The source file is not stored; the audit record keeps its SHA-256 digest, timestamp, row count, store, and importing subject. Files are limited to 10 MiB and 20,000 rows.

The owner-only inventory API exposes `GET /api/v1/imports/inventory/history`, `POST /api/v1/imports/inventory/preview?store_id=...`, and `POST /api/v1/imports/inventory/commit?store_id=...`. The POST body is raw CSV with `Content-Type: text/csv`.

## Development checks

    python -m pytest
    ruff check backend tests
    cd frontend
    npm.cmd run lint
    npm.cmd run build

GitHub Actions runs Ruff and pytest, applies migrations and checks seed idempotence against PostgreSQL, lints and builds the frontend, and builds/smoke-tests the complete Compose stack. The test suite itself uses isolated SQLite databases.

Business metrics are deterministic backend calculations. Any future LLM integration must use allowlisted backend tools and must never receive arbitrary SQL access.
