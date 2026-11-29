export type AnalyticsCoverage = {
  sales_start_date: string | null
  sales_end_date: string | null
  inventory_as_of: string | null
  currencies: string[]
}

export type OrganizationMembership = {
  organization_id: string
  slug: string
  name: string
  role: string
}

export type ApiCredentials = {
  accessToken: string | null
  organizationId: string | null
}

export type ImportStore = {
  id: string
  name: string
  currency: string
}

export type SalesImportIssue = {
  row: number | null
  code: string
  message: string
}

export type SalesImportPreview = {
  store_id: string
  source_sha256: string
  valid: boolean
  input_rows: number
  order_count: number
  line_count: number
  error_count: number
  errors: SalesImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}

export type SalesImportResult = {
  import_batch_id: string
  store_id: string
  source_sha256: string
  input_rows: number
  order_count: number
  line_count: number
  created_at: string
  already_imported: boolean
}

export type SalesImportHistoryItem = Omit<SalesImportResult, "already_imported">

export type ProductImportIssue = SalesImportIssue

export type ProductImportPreview = {
  source_sha256: string
  valid: boolean
  input_rows: number
  products_created: number
  products_updated: number
  error_count: number
  errors: ProductImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}

export type ProductImportResult = {
  import_batch_id: string
  source_sha256: string
  input_rows: number
  products_created: number
  products_updated: number
  created_at: string
  already_imported: boolean
}

export type ProductImportHistoryItem = Omit<ProductImportResult, "already_imported">

export type InventoryImportIssue = SalesImportIssue

export type InventoryImportPreview = {
  store_id: string
  source_sha256: string
  valid: boolean
  snapshot_at: string | null
  input_rows: number
  products_count: number
  error_count: number
  errors: InventoryImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}

export type InventoryImportResult = {
  import_batch_id: string
  store_id: string
  source_sha256: string
  snapshot_at: string
  input_rows: number
  products_count: number
  created_at: string
  already_imported: boolean
}

export type InventoryImportHistoryItem = Omit<InventoryImportResult, "already_imported"> & {
  user_subject: string
}

export type CurrencyMetric = {
  currency: string
  net_sales: string
  units_sold: number
  orders_count: number
}

export type SalesSummary = {
  start_date: string
  end_date: string
  definition: string
  metrics_by_currency: CurrencyMetric[]
}

export type ProfitMetric = {
  currency: string
  net_sales: string
  cost_of_goods_sold: string
  gross_profit: string
  gross_margin_pct: string | null
  units_sold: number
  orders_count: number
}

export type ProfitSummary = {
  start_date: string
  end_date: string
  definition: string
  metrics_by_currency: ProfitMetric[]
}

export type SalesTrendPoint = {
  date: string
  currency: string
  net_sales: string
  units_sold: number
  orders_count: number
}

export type TopProduct = {
  product_id: string
  sku: string
  product_name: string
  category: string
  currency: string
  net_sales: string
  units_sold: number
  orders_count: number
}

export type InventoryItem = {
  store_id: string
  store_name: string
  product_id: string
  sku: string
  product_name: string
  snapshot_at: string
  on_hand: number
  reserved: number
  incoming: number
  available_units: number
  units_sold_in_window: number
  days_of_cover: number | null
  status: "out_of_stock" | "no_recent_demand" | "low_stock" | "healthy"
}

export type InventoryHealth = {
  as_of: string
  lookback_days: number
  low_stock_days: number
  definition: string
  items: InventoryItem[]
}

export type DashboardData = {
  summary: SalesSummary
  profit: ProfitSummary
  trend: SalesTrendPoint[]
  products: TopProduct[]
  inventory: InventoryHealth
}

export type AnalystToolUse = {
  name: string
  audit_id: string
}

export type AnalystAnswer = {
  answer: string
  agent_run_id: string
  tools_used: AnalystToolUse[]
}

export type AgentRunAudit = {
  id: string
  agent_name: string
  model: string
  question_chars: number
  outcome: "running" | "succeeded" | "failed"
  tool_names: string[]
  tool_audit_ids: string[]
  error_code: string | null
  duration_ms: number
  created_at: string
}

export type ToolExecutionAudit = {
  id: string
  agent_run_id: string | null
  tool_name: string
  input_arguments: Record<string, unknown>
  result_summary: Record<string, unknown> | null
  outcome: "succeeded" | "failed" | "denied"
  error_code: string | null
  duration_ms: number
  created_at: string
}

async function requestJson<T>(
  path: string,
  credentials: ApiCredentials,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set("Accept", "application/json")
  if (credentials.accessToken) headers.set("Authorization", `Bearer ${credentials.accessToken}`)
  if (credentials.organizationId) headers.set("X-Organization-ID", credentials.organizationId)
  const response = await fetch(path, { ...init, headers })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = (await response.json()) as {
        detail?: string | { errors?: SalesImportIssue[] }
      }
      if (typeof body.detail === "string") {
        message = body.detail
      } else if (body.detail && Array.isArray(body.detail.errors)) {
        message = body.detail.errors
          .map((issue) => `${issue.row ? `Row ${issue.row}: ` : ""}${issue.message}`)
          .join(" ")
      }
    } catch {
      // Keep the status-based message if the server did not return JSON.
    }
    throw new Error(message)
  }
  return (await response.json()) as T
}

function getJson<T>(path: string, credentials: ApiCredentials, signal?: AbortSignal): Promise<T> {
  return requestJson(path, credentials, { signal })
}

function query(params: Record<string, string | number | null>): string {
  const values = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null) values.set(key, String(value))
  }
  return values.toString()
}

export function getMyOrganizations(accessToken: string | null): Promise<OrganizationMembership[]> {
  return getJson<OrganizationMembership[]>("/api/v1/identity/organizations", {
    accessToken,
    organizationId: null,
  })
}

export function getImportStores(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<ImportStore[]> {
  return getJson("/api/v1/imports/stores", credentials, signal)
}

export function getSalesImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<SalesImportHistoryItem[]> {
  return getJson("/api/v1/imports/sales/history", credentials, signal)
}

export function getProductImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<ProductImportHistoryItem[]> {
  return getJson("/api/v1/imports/products/history", credentials, signal)
}

export function getInventoryImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<InventoryImportHistoryItem[]> {
  return getJson("/api/v1/imports/inventory/history", credentials, signal)
}

function postCsv<T>(
  path: string,
  file: File,
  credentials: ApiCredentials,
  queryParameters?: Record<string, string>,
): Promise<T> {
  const query = new URLSearchParams(queryParameters).toString()
  return requestJson(query ? `${path}?${query}` : path, credentials, {
    method: "POST",
    headers: { "Content-Type": "text/csv; charset=utf-8" },
    body: file,
  })
}

export function previewSalesImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<SalesImportPreview> {
  return postCsv("/api/v1/imports/sales/preview", file, credentials, { store_id: storeId })
}

export function commitSalesImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<SalesImportResult> {
  return postCsv("/api/v1/imports/sales/commit", file, credentials, { store_id: storeId })
}

export function previewProductImport(
  file: File,
  credentials: ApiCredentials,
): Promise<ProductImportPreview> {
  return postCsv("/api/v1/imports/products/preview", file, credentials)
}

export function commitProductImport(
  file: File,
  credentials: ApiCredentials,
): Promise<ProductImportResult> {
  return postCsv("/api/v1/imports/products/commit", file, credentials)
}

export function previewInventoryImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<InventoryImportPreview> {
  return postCsv("/api/v1/imports/inventory/preview", file, credentials, { store_id: storeId })
}

export function commitInventoryImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<InventoryImportResult> {
  return postCsv("/api/v1/imports/inventory/commit", file, credentials, { store_id: storeId })
}

export function getCoverage(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<AnalyticsCoverage> {
  return getJson("/api/v1/analytics/coverage", credentials, signal)
}

export function getDashboardData(
  startDate: string,
  endDate: string,
  inventoryAsOf: string | null,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<DashboardData> {
  const range = query({ start_date: startDate, end_date: endDate })
  const inventoryQuery = query({ as_of: inventoryAsOf, lookback_days: 30 })
  return Promise.all([
    getJson<SalesSummary>(`/api/v1/analytics/sales?${range}`, credentials, signal),
    getJson<{ points: SalesTrendPoint[] }>(`/api/v1/analytics/sales/trend?${range}`, credentials, signal),
    getJson<{ items: TopProduct[] }>(`/api/v1/analytics/products/top?${range}&limit=5`, credentials, signal),
    getJson<InventoryHealth>(`/api/v1/analytics/inventory/health?${inventoryQuery}`, credentials, signal),
    getJson<ProfitSummary>(`/api/v1/analytics/profit?${range}`, credentials, signal),
  ]).then(([summary, trend, products, inventory, profit]) => ({
    summary,
    profit,
    trend: trend.points,
    products: products.items,
    inventory,
  }))
}

export function askAnalyst(question: string, credentials: ApiCredentials): Promise<AnalystAnswer> {
  return requestJson<AnalystAnswer>("/api/v1/assistant/ask", credentials, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ question }),
  })
}

export function getAgentRunAudits(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<{ items: AgentRunAudit[] }> {
  return getJson("/api/v1/assistant/agent-runs?limit=20", credentials, signal)
}

export function getToolExecutionAudits(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<{ items: ToolExecutionAudit[] }> {
  return getJson("/api/v1/assistant/tool-audits?limit=20", credentials, signal)
}
