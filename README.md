# CommerceOS

CommerceOS is a portfolio project for commerce operations and intelligence. It is a modular monolith with a FastAPI backend, SQLAlchemy/PostgreSQL persistence, and a React/TypeScript frontend. It supports native email/password accounts, OIDC sign-in, isolated workspaces, catalog/customer/sales/inventory CSV imports, customer purchase history, and a bounded Commerce Analyst that can optionally explain results from read-only analytics tools. It does not yet connect to external commerce platforms.

See [the architecture guide](docs/architecture.md) for the current MVP boundaries, module responsibilities, data rules, AI safety limits, and deferred roadmap.

## Local setup

Requires Python 3.13, Node.js 20.19+ (or 22.12+), and npm. In PowerShell, from the repository root, set up the backend:

    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -e ".[dev]"
    Copy-Item .env.example .env
    # For Vite, set COMMERCEOS_APP_BASE_URL to the exact frontend origin (e.g. http://localhost:5173).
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

Open `http://127.0.0.1:8080`; API docs are at `http://127.0.0.1:8000/docs`. Compose applies Alembic migrations before starting the API. The seed command is separate and idempotent. In the local stack, `VITE_DEMO_MODE=true` exposes the button for the seeded demo workspace; set it to `false` for production builds. Set OIDC values in `.env` before building the frontend if you want to try browser sign-in; changing VITE values requires rebuilding the frontend image.

The container excludes the optional OpenAI SDK by default. To use the analyst with Compose, set `COMMERCEOS_DOCKER_ENABLE_AI=true` and `COMMERCEOS_OPENAI_API_KEY` in `.env`, then rebuild with `docker compose up --build -d`.

`docker compose down` stops the stack and keeps the database volume. `docker compose down --volumes` also deletes the local PostgreSQL data. The sample database password and development identity are for local use; configure real credentials and production OIDC before deploying outside localhost.

The synthetic seed is deterministic. It creates 90 days ending today by default; the dashboard reads available date coverage and selects the latest 30 days. Re-running it does not duplicate sales or inventory, and it backfills eight synthetic demo customers and links only seed-owned orders. After upgrading an existing database, run `python -m commerceos.seed` once to add these customer examples. Use `--end-date YYYY-MM-DD` and `--days N` against a fresh database to choose another period. Seed data belongs to the `demo` workspace, which is labeled separately from user-created live workspaces.

## Phase 3: safe analytics tools

The API exposes seven typed, read-only tools backed by the same deterministic analytics services as the dashboard. They are available to owner, admin, analyst, and viewer memberships. Each tool invocation that reaches the registry, including calls rejected for an unknown tool, invalid arguments, or role, writes a tenant-scoped audit record. Audit records contain validated arguments, a compact result summary, outcome, duration, and a stable error code; malformed or unknown tool requests do not store their raw arguments. Owners can list the latest audit records for their organization.

- `GET /api/v1/assistant/tools` lists the caller's available tool definitions and JSON input schemas.
- `POST /api/v1/assistant/tools/{tool_name}/invoke` runs one allowlisted tool. Provide an `arguments` object in the JSON body.
- `GET /api/v1/assistant/tool-audits?limit=50` lists recent organization audit records for owners.

For example, with the local development identity configured in `.env`, invoke a sales summary from PowerShell:

    Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/assistant/tools/sales_summary/invoke -ContentType 'application/json' -Body '{"arguments":{"start_date":"2025-03-01","end_date":"2025-03-31"}}'

This milestone does not connect an LLM or external provider. An orchestration layer can later consume the typed catalog, while tool allowlisting, role checks, tenant scoping, and business calculations remain in application code. There is no SQL execution tool.

## Phase 4: bounded Commerce Analyst

The dashboard includes the Commerce Analyst backed by the OpenAI Responses API. Before asking the model, the backend records and supplies the organization's available sales dates, inventory date, and currencies. The model can call only the registered read-only analytics functions; application code validates and executes every call, enforces a four-call total budget including the coverage preflight, and keeps all business calculations deterministic. Saved conversations support follow-ups; there is no multi-agent framework, RAG, or write action.

To enable it, run `pip install -e ".[dev,ai]"` from the repository root, then put an API key in `.env` as `COMMERCEOS_OPENAI_API_KEY` and restart the backend. `COMMERCEOS_OPENAI_MODEL` selects the model (default `gpt-5.5`). Without the SDK and key, the dashboard and analytics API still run, and an analyst request returns a clear not-configured response.

Prompts, selected recent conversation messages, and the analytics results needed for an answer are sent to the configured provider. Provider-side response storage is disabled. Successful questions and answers are saved in the CommerceOS database in a conversation private to the creating user and active organization. Each conversation retains up to 100 messages; a follow-up sends at most the most recent 12 messages and 12,000 characters. Users can delete their own conversations. Deletion removes saved message text but leaves run and tool audit metadata for owner review. Use synthetic data unless you have reviewed both your provider's data handling and your own database retention for the information you plan to send.

- `POST /api/v1/assistant/ask` accepts `{"question":"Summarize sales from 2025-03-01 to 2025-03-31","conversation_id":null}`. Omit or null the ID to start a conversation; include the returned `conversation_id` for a follow-up.
- `GET /api/v1/assistant/conversations` lists the caller's saved conversations; `GET /api/v1/assistant/conversations/{id}` reads one thread; `DELETE /api/v1/assistant/conversations/{id}` deletes that user's thread and saved messages.
- `GET /api/v1/assistant/agent-runs?limit=50` lists tenant-scoped run metadata for owners.
- `GET /api/v1/assistant/tool-audits?limit=50` lists tenant-scoped tool invocation records for owners.

Owners can inspect recent analyst runs and tool calls in the dashboard's Analyst audit trail. It shows run outcomes, model and timing metadata, validated tool inputs, compact result summaries, and links between run and tool audit IDs. The audit trail does not duplicate or expose conversation text.

## Phase 5: gross profitability

Profit analytics use each order line's cost snapshot at sale: gross profit is net sales less adjusted cost of goods sold, and gross margin is gross profit divided by positive net sales. Merchandise refunds reduce net sales on their refund date; cost reverses only for explicitly restocked quantities. Operating profit subtracts source-recorded expenses on their incurred dates. Results stay separated by currency, with no FX conversion. This is not net profit; tax treatment, advertising attribution, and shipping allocation are not inferred.

## Phase 6: analyst evaluation

Run `python -m commerceos.evaluation` from the repository root after the local database is migrated and seeded and the optional AI SDK/key are configured. It builds four questions from the latest available 30-day sales period and current inventory snapshot, then reports tool-selection accuracy, argument accuracy, and average duration. Running it makes live provider requests that may incur API charges; each case creates the normal agent and tool audit rows. The report does not grade prose or financial correctness, so review answers separately; the automated test suite uses a fake provider and never makes live model calls.

## Analytics API

- `GET /healthz/live` and `GET /healthz/ready`
- `GET /api/v1/analytics/coverage`
- `GET /api/v1/analytics/sales?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/sales/export.csv?start_date=2025-03-01&end_date=2025-03-31` downloads a tenant-scoped sales line report for the selected local-date range. It includes order and product references, quantities, discounts, net sales, cost snapshots, and gross profit; spreadsheet formula-like text cells are escaped.
- `GET /api/v1/analytics/refunds/export.csv?start_date=2025-03-01&end_date=2025-03-31` downloads tenant-scoped refund lines by local refund date, including source batch and importing actor; spreadsheet formula-like text cells are escaped.
- `GET /api/v1/analytics/expenses/export.csv?start_date=2025-03-01&end_date=2025-03-31` downloads owner/admin-only organization expense records by local incurred date, including source batch and importing actor.
- `GET /api/v1/analytics/sales/trend?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/profit?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/profit/trend?start_date=2025-03-01&end_date=2025-03-31`
- `GET /api/v1/analytics/products/top?start_date=2025-03-01&end_date=2025-03-31&limit=5`
- `GET /api/v1/analytics/inventory/health?as_of=2025-03-31&lookback_days=30`

Gross sales means line item price times quantity for completed orders. Net sales subtract line discounts and merchandise refunds processed in the selected period; tax and shipping are excluded from net sales. Sold units and order counts remain gross. Explicitly restocked refund quantities reverse captured cost of goods sold, but do not change inventory; inventory availability comes from physical snapshots. Operating profit is gross profit less source-recorded expenses on their incurred dates, without estimating or allocating expenses. Days of cover uses completed units sold during the requested lookback window. Incoming stock is reported but not counted as available. Date boundaries and coverage use the organization's reporting time zone; stored timestamps remain UTC. Future-dated orders, refunds, expenses, and inventory are excluded from reports, and sales/refund/expense CSV imports reject future timestamps.

## Identity, workspaces, and tenant access

In local development, the sign-in screen supports native email/password accounts and an explicit local demo option. New accounts complete workspace setup by creating an organization and its first store; new organizations are marked `live` and start empty. Synthetic seed data is marked `demo` and stays in its own organization. Account membership discovery only returns organizations owned by that account. The fixed `COMMERCEOS_DEVELOPMENT_USER` remains available for the local demo and is never a production identity.

Native account passwords are validated and stored with scrypt hashes. CommerceOS issues opaque, revocable server-side sessions in HttpOnly, SameSite cookies and checks a separate CSRF token on writes. Session tokens are stored only as hashes. Password reset links expire after 30 minutes and are single-use. When SMTP is configured, registration requires email verification; production account registration also requires an HTTPS app URL, a 32-character session secret, and STARTTLS email delivery. Without SMTP, verification shortcuts and reset links are available only in development. Configure SMTP and session values in `.env` before exposing accounts beyond localhost.

For OIDC, set the backend issuer, audience, and JWKS URL and copy `frontend/.env.example` to `frontend/.env.local`; set `VITE_OIDC_AUTHORITY` and `VITE_OIDC_CLIENT_ID`. Register a public client using Authorization Code with PKCE. Allow the frontend callback URI and post-logout URI for the actual origin. CommerceOS validates the RS256 token, issuer, audience, and expiry, then obtains roles from organization membership; token role claims are ignored. Native accounts can be used alongside OIDC.

The frontend keeps the selected organization for the current tab. Serve the frontend and API from the same origin or use a same-origin reverse proxy so cookie and CSRF protections apply as intended. OIDC browser discovery and token requests must be allowed for the frontend origin. Roles are owner, admin, analyst, and viewer: owners/admins can manage imports, all four roles can read analytics, and owner audit access remains owner-only. Owners and admins can manage workspace access in the Team section. Invitations are single-use, expire after seven days, and can be revoked; CommerceOS stores only a hash of each invite token. Production invitations require SMTP delivery. Invite acceptance currently requires a verified native CommerceOS account whose email matches the invitation; OIDC members can still be managed, but OIDC email claims are not yet used to accept invites. The workspace owner cannot be removed or demoted through team management, and only owners can manage administrators. Owners can update the workspace name and reporting time zone in Workspace Settings; time zone changes affect date grouping but do not rewrite stored timestamps.

## Catalog, sales, and inventory operations

Owners and admins can load a product catalog before sales. Product CSV uses these columns:

```csv
sku,name,category,unit_cost
SKU-TEE-001,Everyday Tee,Apparel,350.00
```

The preview shows new SKUs and existing SKUs that will be updated. Each SKU may appear once per file; name, category, and unit cost must be valid, and unit cost must be nonnegative with at most two decimal places. Files are limited to 10 MiB and 20,000 rows. Commit creates or updates all rows atomically, with a tenant-scoped audit record and exact-file idempotence. Updating a product changes its current catalog name, category, and unit cost; historical order-line cost snapshots stay as imported.

The product import API exposes `GET /api/v1/imports/products/history`, `POST /api/v1/imports/products/preview`, and `POST /api/v1/imports/products/commit`. The POST body is raw CSV with `Content-Type: text/csv`. Run `alembic upgrade head` to create the import audit tables before using these imports.

Owners and admins can import tenant-scoped customer records and review their linked purchase history. The CSV header is:

```csv
customer_ref,name,email
CRM-1001,Ada Customer,ada@example.com
CRM-1002,Grace Shopper,
```

`customer_ref` must be stable and unique within the source file; email can be blank. Import preview validates the full file. Commit creates or updates customers by that reference, records the actor and source digest, and is atomic and idempotent for an exact file. The uploaded file is not retained. Customer names and email addresses are personal data, so customer directory, profiles, and import history require an owner or admin role.

The customer import API exposes `GET /api/v1/imports/customers/history`, `POST /api/v1/imports/customers/preview`, and `POST /api/v1/imports/customers/commit`; bodies are raw CSV with `Content-Type: text/csv`. `GET /api/v1/customers?search=...&limit=50&offset=0` returns a tenant-scoped directory; `GET /api/v1/customers/{customer_id}` returns one profile with recent linked orders. Apply migration `0012_customer_intelligence` before using these endpoints.

Customer metrics use only completed orders whose sales CSV rows include a known `customer_ref`. Spend is actual net sales, grouped by currency without conversion. Average order value is computed per currency. Recency uses workspace-local dates: recent through 30 days, cooling 31–90 days, and dormant after 90 days. These are descriptive rules, not predicted customer value. Existing sales CSV headers remain valid; add an optional final `customer_ref` column to link order lines, and keep it consistent across every row of one order. Import customers before linked sales.

Owners and admins can import sales for a store in their organization from the dashboard. The import preview validates the complete file without writing orders. Commit revalidates the file, then creates all orders, lines, and an import audit record in one transaction. A failed validation or database conflict writes no sales rows. Recommitting the exact same file for the same store returns the prior result; it does not duplicate orders.

The UTF-8 CSV must use these columns:

```csv
order_ref,placed_at,status,currency,sku,quantity,unit_price,discount,unit_cost_at_sale
POS-1001,2025-04-01T10:30:00+05:30,completed,INR,SKU-TEE-001,2,799.00,50.00,350.00
```

Each row is one order line. `unit_price` and `unit_cost_at_sale` are per-unit amounts; `discount` is the total discount for the line. Amounts allow at most two decimal places, and discount cannot exceed quantity multiplied by unit price. `placed_at` must include a timezone. The SKU must already exist in the selected organization, currency must match the store, and each order's rows must agree on date, status, and currency. Existing order references are rejected. Files are limited to 10 MiB and 20,000 rows. The original file and its name are not stored; the audit record stores its SHA-256 digest, row counts, store, importing subject, and timestamp. Inventory is not imported by this endpoint.

The owner/admin import API exposes `GET /api/v1/imports/stores`, `GET /api/v1/imports/sales/history`, and `POST /api/v1/imports/sales/preview?store_id=...` / `POST /api/v1/imports/sales/commit?store_id=...`. The POST body is the raw CSV with `Content-Type: text/csv`.

Owners and admins can import source refund records from the dashboard. Refunds are linked to an existing completed order and its SKU lines; imported records are append-only and exact-file idempotent. The UTF-8 CSV uses:

```csv
refund_ref,order_ref,refunded_at,sku,quantity,restocked_quantity,refund_amount
RET-2001,POS-1001,2025-04-04T13:20:00+05:30,SKU-TEE-001,1,1,749.00
```

`refund_amount` is the merchandise amount in the order currency, after discounts, and excludes tax and shipping. A refund reference can span multiple lines for the same order. Cumulative refunded quantity cannot exceed sold quantity, cumulative restocked quantity cannot exceed refunded quantity, and cumulative refund amount cannot exceed the original discounted line total. Refund dates must include a timezone and cannot precede the order. Refunds are reported on their processing date; they do not rewrite original order periods. Only restocked quantities reverse captured product cost. Inventory is never automatically increased; record a physical count through an inventory snapshot or stocktake. API routes are `GET /api/v1/imports/refunds/history`, `GET /api/v1/imports/refunds/transactions`, and `POST /api/v1/imports/refunds/preview?store_id=...` / `POST /api/v1/imports/refunds/commit?store_id=...`. The `0015_refund_ledger` migration must be applied first.

Owners and admins can also import source-recorded operating expenses. Expenses are organization-level because the current product has no reliable store-allocation rule; each entry remains in its provided currency and affects operating profit on its incurred date. CommerceOS does not estimate missing expenses or allocate them to products. The UTF-8 CSV uses:

```csv
expense_ref,incurred_at,currency,category,description,amount
EXP-3001,2025-04-05T12:00:00+05:30,INR,advertising,Search campaign,2500.00
EXP-3002,2025-04-05T13:15:00+05:30,USD,software,Monthly subscription,19.00
```

Expense references must be unique within the organization. Currency is a three-letter code, category is normalized for grouping, and amount must be nonzero; negative source entries can record credits or corrections without editing prior audit rows. Dates must include a timezone and cannot be in the future. Files use preview/commit, row and size limits, atomic writes, actor/source-hash audit records, and exact-file idempotence. Expense history, transaction details, imports, and CSV export require an owner or admin role. Routes are `GET /api/v1/imports/expenses/history`, `GET /api/v1/imports/expenses/transactions`, `POST /api/v1/imports/expenses/preview`, `POST /api/v1/imports/expenses/commit`, and `GET /api/v1/analytics/expenses/export.csv?start_date=...&end_date=...`. Apply migration `0016_expense_ledger` before using these endpoints.

Owners and admins can also append inventory snapshots for a store in their organization. The UTF-8 CSV uses one timezone-aware observation time shared by every row:

```csv
observed_at,sku,on_hand,reserved,incoming
2025-04-15T18:30:00+05:30,SKU-TEE-001,45,5,20
```

SKUs must already exist in the organization, counts must be whole numbers from zero through 2,147,483,647, and each SKU may appear once in a file. The import appends only the SKUs present in the file; it does not infer zero stock for omitted SKUs or overwrite earlier snapshots. A store/SKU/time combination that already has a snapshot is rejected. Recommitting the same file for the same store is idempotent. The source file is not stored; the audit record keeps its SHA-256 digest, timestamp, row count, store, and importing subject. Files are limited to 10 MiB and 20,000 rows.

The owner/admin inventory API exposes `GET /api/v1/imports/inventory/history`, `POST /api/v1/imports/inventory/preview?store_id=...`, and `POST /api/v1/imports/inventory/commit?store_id=...`. The POST body is raw CSV with `Content-Type: text/csv`.

Owners and admins can also record one verified physical count from the dashboard. Each stocktake appends a new inventory snapshot and a linked audit record containing the actor, reason, previous count (if known), and counted values. It never edits or deletes a prior snapshot. An uncounted product starts with blank fields instead of assuming zero. Requests include a UUID idempotency key so a retry of the same submission does not duplicate the count; reusing that key with changed data returns a conflict.

- `GET /api/v1/inventory/stocktakes/catalog?store_id=...` lists this organization's products and the latest snapshot for the selected store.
- `POST /api/v1/inventory/stocktakes` records one product count. The JSON body includes `store_id`, `product_id`, `request_id`, `on_hand`, `reserved`, `incoming`, and a required reason.
- `GET /api/v1/inventory/stocktakes/history?limit=10` lists recent stocktakes for the organization.

Stocktake reads and writes require owner or admin membership. The Commerce Analyst has no write tool.

## Development checks

    python -m pytest
    ruff check backend tests
    cd frontend
    npm.cmd run lint
    npm.cmd run build

GitHub Actions runs Ruff and pytest, applies migrations and checks seed idempotence against PostgreSQL, lints and builds the frontend, and builds/smoke-tests the complete Compose stack. The test suite itself uses isolated SQLite databases.

Business metrics are deterministic backend calculations. Any future LLM integration must use allowlisted backend tools and must never receive arbitrary SQL access.
