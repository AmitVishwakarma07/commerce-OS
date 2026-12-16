export type AnalyticsCoverage = {
  sales_start_date: string | null
  sales_end_date: string | null
  reporting_start_date: string | null
  reporting_end_date: string | null
  inventory_as_of: string | null
  currencies: string[]
}

export type OrganizationMembership = {
  organization_id: string
  slug: string
  name: string
  role: string
  data_mode: "demo" | "live"
  reporting_timezone: string | null
  business_type: string | null
  industry: string | null
  country_code: string | null
  website_url: string | null
  business_size: string | null
}

export type WorkspaceMember = {
  user_subject: string
  full_name: string | null
  email: string | null
  role: "owner" | "admin" | "analyst" | "viewer"
  is_current: boolean
}

export type WorkspaceInvitation = {
  id: string
  email: string
  role: "admin" | "analyst" | "viewer"
  created_by: string
  created_at: string
  expires_at: string
}

export type CreatedWorkspaceInvitation = WorkspaceInvitation & {
  message: string
  development_invitation_url: string | null
}

export type WorkspaceInvitationPreview = {
  workspace_name: string
  email: string
  role: "admin" | "analyst" | "viewer"
  expires_at: string
}

export type AccountUser = { id: string; full_name: string; email: string }
export type AccountSession = { user: AccountUser; expires_at: string }
export type RegistrationResult = AccountUser & {
  verification_required: boolean
  development_verification_url: string | null
}
export type AccountMessage = {
  message: string
  development_reset_url: string | null
  development_verification_url: string | null
}
export type NewWorkspace = {
  name: string
  slug: string
  store_name: string
  timezone: string
  currency: string
  business_type: "retailer" | "brand" | "marketplace" | "wholesaler" | "other"
  industry: string
  country_code: string
  website_url: string | null
  business_size: "solo" | "small" | "medium" | "large" | "enterprise"
}

export type WorkspacePreferences = Pick<OrganizationMembership, "name" | "reporting_timezone">

export type ApiCredentials = {
  accessToken: string | null
  organizationId: string | null
}

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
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

export type RefundImportPreview = {
  store_id: string
  source_sha256: string
  valid: boolean
  input_rows: number
  refund_count: number
  line_count: number
  error_count: number
  errors: SalesImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}
export type RefundImportResult = {
  import_batch_id: string
  store_id: string
  source_sha256: string
  input_rows: number
  refund_count: number
  line_count: number
  created_at: string
  already_imported: boolean
}
export type RefundImportHistoryItem = Omit<RefundImportResult, "already_imported"> & {
  user_subject: string
}
export type RefundTransaction = {
  refund_id: string
  refund_line_id: string
  refund_ref: string
  order_ref: string
  refunded_at: string
  currency: string
  sku: string
  quantity: number
  restocked_quantity: number
  refund_amount: string
  import_batch_id: string
  imported_by: string
}
export type ExpenseImportPreview = {
  source_sha256: string
  valid: boolean
  input_rows: number
  expense_count: number
  total_by_currency: Record<string, string>
  error_count: number
  errors: SalesImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}
export type ExpenseImportResult = {
  import_batch_id: string
  source_sha256: string
  input_rows: number
  expense_count: number
  created_at: string
  already_imported: boolean
}
export type ExpenseImportHistoryItem = Omit<ExpenseImportResult, "already_imported"> & {
  user_subject: string
}
export type ExpenseTransaction = {
  expense_id: string
  expense_ref: string
  incurred_at: string
  currency: string
  category: string
  description: string | null
  amount: string
  import_batch_id: string
  imported_by: string
  imported_at: string
}
export type ExpenseCategoryMetric = { currency: string; category: string; amount: string }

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

export type CustomerImportIssue = SalesImportIssue
export type CustomerImportPreview = {
  source_sha256: string
  valid: boolean
  input_rows: number
  customers_created: number
  customers_updated: number
  error_count: number
  errors: CustomerImportIssue[]
  already_imported: boolean
  import_batch_id: string | null
}
export type CustomerImportResult = {
  import_batch_id: string
  source_sha256: string
  input_rows: number
  customers_created: number
  customers_updated: number
  created_at: string
  already_imported: boolean
}
export type CustomerImportHistoryItem = Omit<CustomerImportResult, "already_imported">
export type CustomerCurrencyValue = {
  currency: string
  orders_count: number
  refunds: string
  net_sales: string
  average_order_value: string
}
export type CustomerDirectoryItem = {
  id: string
  customer_ref: string
  name: string
  email: string | null
  completed_orders: number
  last_order_at: string | null
  recency: "recent" | "cooling" | "dormant" | "no_orders"
  repeat_customer: boolean
  spend_by_currency: CustomerCurrencyValue[]
}
export type CustomerDirectoryResponse = {
  items: CustomerDirectoryItem[]
  total_count: number
  limit: number
  offset: number
}
export type CustomerProfile = CustomerDirectoryItem & {
  recent_orders: Array<{
    order_ref: string
    placed_at: string
    status: "completed" | "cancelled"
    currency: string
    refunds: string
    net_sales: string
    store_name: string
  }>
}

export type CurrencyMetric = {
  currency: string
  gross_sales: string
  discounts: string
  refunds: string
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
  refunds: string
  net_sales: string
  cost_of_goods_sold: string
  cost_of_goods_reversed: string
  gross_profit: string
  gross_margin_pct: string | null
  operating_expenses: string
  operating_profit: string
  units_sold: number
  orders_count: number
}

export type ProfitSummary = {
  start_date: string
  end_date: string
  definition: string
  metrics_by_currency: ProfitMetric[]
  expenses_by_category: ExpenseCategoryMetric[]
}

export type SalesTrendPoint = {
  date: string
  currency: string
  refunds: string
  net_sales: string
  units_sold: number
  orders_count: number
}

export type ProfitTrendPoint = {
  date: string
  currency: string
  refunds: string
  net_sales: string
  cost_of_goods_sold: string
  cost_of_goods_reversed: string
  gross_profit: string
  gross_margin_pct: string | null
  operating_expenses: string
  operating_profit: string
}

export type TopProduct = {
  product_id: string
  sku: string
  product_name: string
  category: string
  currency: string
  refunds: string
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

export type StocktakeCatalogItem = {
  product_id: string
  sku: string
  product_name: string
  category: string
  snapshot_at: string | null
  on_hand: number | null
  reserved: number | null
  incoming: number | null
}

export type InventoryStocktake = {
  stocktake_id: string
  inventory_snapshot_id: string
  request_id: string
  store_id: string
  store_name: string
  product_id: string
  sku: string
  product_name: string
  user_subject: string
  reason: string
  previous_snapshot_id: string | null
  previous_snapshot_at: string | null
  previous_on_hand: number | null
  previous_reserved: number | null
  previous_incoming: number | null
  counted_on_hand: number
  counted_reserved: number
  counted_incoming: number
  created_at: string
  already_recorded: boolean
}

export type DashboardData = {
  summary: SalesSummary
  profit: ProfitSummary
  trend: SalesTrendPoint[]
  profitTrend: ProfitTrendPoint[]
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
  conversation_id: string
  tools_used: AnalystToolUse[]
}

export type AgentConversationSummary = {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export type AgentConversationMessage = {
  id: string
  position: number
  role: "user" | "assistant"
  content: string
  agent_run_id: string | null
  created_at: string
}

export type AgentConversationDetail = AgentConversationSummary & {
  messages: AgentConversationMessage[]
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
  const method = (init.method ?? "GET").toUpperCase()
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrfToken = document.cookie
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith("commerceos_csrf="))
      ?.slice("commerceos_csrf=".length)
    if (csrfToken) headers.set("X-CSRF-Token", decodeURIComponent(csrfToken))
  }
  const response = await fetch(path, { ...init, headers, credentials: "include" })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = (await response.json()) as {
        detail?: string | { errors?: SalesImportIssue[] } | { msg?: string; loc?: string[] }[]
      }
      if (typeof body.detail === "string") {
        message = body.detail
      } else if (Array.isArray(body.detail)) {
        message = body.detail
          .map((issue) => issue.msg ?? "Invalid request.")
          .join(" ")
      } else if (body.detail && Array.isArray(body.detail.errors)) {
        message = body.detail.errors
          .map((issue) => `${issue.row ? `Row ${issue.row}: ` : ""}${issue.message}`)
          .join(" ")
      }
    } catch {
      // Keep the status-based message if the server did not return JSON.
    }
    throw new ApiError(message, response.status)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

function getJson<T>(path: string, credentials: ApiCredentials, signal?: AbortSignal): Promise<T> {
  return requestJson(path, credentials, { signal })
}

async function getBlob(path: string, credentials: ApiCredentials): Promise<Blob> {
  const headers = new Headers({ Accept: "text/csv" })
  if (credentials.accessToken) headers.set("Authorization", `Bearer ${credentials.accessToken}`)
  if (credentials.organizationId) headers.set("X-Organization-ID", credentials.organizationId)
  const response = await fetch(path, { headers, credentials: "include" })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = (await response.json()) as { detail?: string }
      if (typeof body.detail === "string") message = body.detail
    } catch {
      // Keep the status-based message if the server did not return JSON.
    }
    throw new ApiError(message, response.status)
  }
  return response.blob()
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

const anonymousCredentials = { accessToken: null, organizationId: null }

export async function getAccountSession(): Promise<AccountSession | null> {
  try {
    return await getJson("/api/v1/auth/session", anonymousCredentials)
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null
    throw error
  }
}

export function loginAccount(email: string, password: string, remember_me: boolean): Promise<AccountUser> {
  return requestJson("/api/v1/auth/login", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, remember_me }),
  })
}

export function registerAccount(input: {
  full_name: string; email: string; password: string; password_confirmation: string; accept_terms: boolean
}): Promise<RegistrationResult> {
  return requestJson("/api/v1/auth/register", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
  })
}

export function logoutAccount(): Promise<void> {
  return requestJson("/api/v1/auth/logout", anonymousCredentials, { method: "POST" })
}

export function requestPasswordReset(email: string): Promise<AccountMessage> {
  return requestJson("/api/v1/auth/forgot-password", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
  })
}

export function resendVerification(email: string): Promise<AccountMessage> {
  return requestJson("/api/v1/auth/resend-verification", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
  })
}

export function verifyEmail(token: string): Promise<AccountMessage> {
  return requestJson("/api/v1/auth/verify-email", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
  })
}

export function resetPassword(token: string, password: string, password_confirmation: string): Promise<AccountMessage> {
  return requestJson("/api/v1/auth/reset-password", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, password, password_confirmation }),
  })
}

export function createWorkspace(workspace: NewWorkspace): Promise<OrganizationMembership> {
  return requestJson("/api/v1/identity/organizations", anonymousCredentials, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(workspace),
  })
}

export function updateWorkspacePreferences(
  preferences: WorkspacePreferences,
  credentials: ApiCredentials,
): Promise<OrganizationMembership> {
  return requestJson("/api/v1/identity/preferences", credentials, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(preferences),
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

export function getRefundImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<RefundImportHistoryItem[]> {
  return getJson("/api/v1/imports/refunds/history", credentials, signal)
}

export function getRefundTransactions(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<RefundTransaction[]> {
  return getJson("/api/v1/imports/refunds/transactions?limit=20", credentials, signal)
}

export function getExpenseImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<ExpenseImportHistoryItem[]> {
  return getJson("/api/v1/imports/expenses/history", credentials, signal)
}

export function getExpenseTransactions(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<ExpenseTransaction[]> {
  return getJson("/api/v1/imports/expenses/transactions?limit=20", credentials, signal)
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

export function getCustomerImportHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<CustomerImportHistoryItem[]> {
  return getJson("/api/v1/imports/customers/history", credentials, signal)
}

export function previewCustomerImport(
  file: File,
  credentials: ApiCredentials,
): Promise<CustomerImportPreview> {
  return postCsv("/api/v1/imports/customers/preview", file, credentials)
}

export function commitCustomerImport(
  file: File,
  credentials: ApiCredentials,
): Promise<CustomerImportResult> {
  return postCsv("/api/v1/imports/customers/commit", file, credentials)
}

export function getCustomers(
  credentials: ApiCredentials,
  search = "",
  limit = 50,
  offset = 0,
  signal?: AbortSignal,
): Promise<CustomerDirectoryResponse> {
  const params = query({ search: search || null, limit, offset })
  return getJson(`/api/v1/customers?${params}`, credentials, signal)
}

export function getCustomerProfile(
  customerId: string,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<CustomerProfile> {
  return getJson(`/api/v1/customers/${encodeURIComponent(customerId)}`, credentials, signal)
}

export function getStocktakeCatalog(
  storeId: string,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<StocktakeCatalogItem[]> {
  const params = query({ store_id: storeId })
  return getJson(`/api/v1/inventory/stocktakes/catalog?${params}`, credentials, signal)
}

export function getInventoryStocktakeHistory(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<InventoryStocktake[]> {
  return getJson("/api/v1/inventory/stocktakes/history?limit=5", credentials, signal)
}

export function recordInventoryStocktake(
  input: {
    store_id: string
    product_id: string
    request_id: string
    on_hand: number
    reserved: number
    incoming: number
    reason: string
  },
  credentials: ApiCredentials,
): Promise<InventoryStocktake> {
  return requestJson("/api/v1/inventory/stocktakes", credentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  })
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

export function previewRefundImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<RefundImportPreview> {
  return postCsv("/api/v1/imports/refunds/preview", file, credentials, { store_id: storeId })
}

export function commitRefundImport(
  storeId: string,
  file: File,
  credentials: ApiCredentials,
): Promise<RefundImportResult> {
  return postCsv("/api/v1/imports/refunds/commit", file, credentials, { store_id: storeId })
}

export function previewExpenseImport(
  file: File,
  credentials: ApiCredentials,
): Promise<ExpenseImportPreview> {
  return postCsv("/api/v1/imports/expenses/preview", file, credentials)
}

export function commitExpenseImport(
  file: File,
  credentials: ApiCredentials,
): Promise<ExpenseImportResult> {
  return postCsv("/api/v1/imports/expenses/commit", file, credentials)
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

export function getSalesSummary(
  startDate: string,
  endDate: string,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<SalesSummary> {
  const range = query({ start_date: startDate, end_date: endDate })
  return getJson(`/api/v1/analytics/sales?${range}`, credentials, signal)
}

export function getProfitSummary(
  startDate: string,
  endDate: string,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<ProfitSummary> {
  const range = query({ start_date: startDate, end_date: endDate })
  return getJson(`/api/v1/analytics/profit?${range}`, credentials, signal)
}

export function exportSalesCsv(
  startDate: string,
  endDate: string,
  credentials: ApiCredentials,
): Promise<Blob> {
  const range = query({ start_date: startDate, end_date: endDate })
  return getBlob(`/api/v1/analytics/sales/export.csv?${range}`, credentials)
}

export function exportRefundsCsv(
  startDate: string,
  endDate: string,
  credentials: ApiCredentials,
): Promise<Blob> {
  const range = query({ start_date: startDate, end_date: endDate })
  return getBlob(`/api/v1/analytics/refunds/export.csv?${range}`, credentials)
}

export function exportExpensesCsv(
  startDate: string,
  endDate: string,
  credentials: ApiCredentials,
): Promise<Blob> {
  const range = query({ start_date: startDate, end_date: endDate })
  return getBlob(`/api/v1/analytics/expenses/export.csv?${range}`, credentials)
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
    getJson<{ points: ProfitTrendPoint[] }>(`/api/v1/analytics/profit/trend?${range}`, credentials, signal),
    getJson<{ items: TopProduct[] }>(`/api/v1/analytics/products/top?${range}&limit=5`, credentials, signal),
    getJson<InventoryHealth>(`/api/v1/analytics/inventory/health?${inventoryQuery}`, credentials, signal),
    getJson<ProfitSummary>(`/api/v1/analytics/profit?${range}`, credentials, signal),
  ]).then(([summary, trend, profitTrend, products, inventory, profit]) => ({
    summary,
    profit,
    trend: trend.points,
    profitTrend: profitTrend.points,
    products: products.items,
    inventory,
  }))
}

export function askAnalyst(
  question: string,
  credentials: ApiCredentials,
  conversationId: string | null,
): Promise<AnalystAnswer> {
  return requestJson<AnalystAnswer>("/api/v1/assistant/ask", credentials, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ question, conversation_id: conversationId }),
  })
}

export function getAgentConversations(
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<{ items: AgentConversationSummary[] }> {
  return getJson("/api/v1/assistant/conversations", credentials, signal)
}

export function getAgentConversation(
  conversationId: string,
  credentials: ApiCredentials,
  signal?: AbortSignal,
): Promise<AgentConversationDetail> {
  return getJson(
    `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
    credentials,
    signal,
  )
}

export function deleteAgentConversation(
  conversationId: string,
  credentials: ApiCredentials,
): Promise<void> {
  return requestJson(
    `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
    credentials,
    { method: "DELETE" },
  )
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

export function getWorkspaceMembers(credentials: ApiCredentials): Promise<WorkspaceMember[]> {
  return getJson("/api/v1/team/members", credentials)
}

export function getWorkspaceInvitations(credentials: ApiCredentials): Promise<WorkspaceInvitation[]> {
  return getJson("/api/v1/team/invitations", credentials)
}

export function createWorkspaceInvitation(
  email: string,
  role: WorkspaceInvitation["role"],
  credentials: ApiCredentials,
): Promise<CreatedWorkspaceInvitation> {
  return requestJson("/api/v1/team/invitations", credentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, role }),
  })
}

export function updateWorkspaceMemberRole(
  user_subject: string,
  role: WorkspaceMember["role"],
  credentials: ApiCredentials,
): Promise<WorkspaceMember> {
  return requestJson("/api/v1/team/members/role", credentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_subject, role }),
  })
}

export function removeWorkspaceMember(user_subject: string, credentials: ApiCredentials): Promise<void> {
  return requestJson("/api/v1/team/members/remove", credentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_subject }),
  })
}

export function revokeWorkspaceInvitation(id: string, credentials: ApiCredentials): Promise<void> {
  return requestJson(`/api/v1/team/invitations/${encodeURIComponent(id)}/revoke`, credentials, {
    method: "POST",
  })
}

export function getWorkspaceInvitationPreview(token: string): Promise<WorkspaceInvitationPreview> {
  return requestJson("/api/v1/team/invitations/preview", anonymousCredentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  })
}

export function getInvitationTokenFromLocation(): string {
  const fragmentToken = new URLSearchParams(window.location.hash.slice(1)).get("token")
  return fragmentToken ?? new URLSearchParams(window.location.search).get("token") ?? ""
}

export function acceptWorkspaceInvitation(token: string): Promise<{ message: string }> {
  return requestJson("/api/v1/team/invitations/accept", anonymousCredentials, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  })
}
