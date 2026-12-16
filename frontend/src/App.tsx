import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react"
import {
  exportSalesCsv,
  exportRefundsCsv,
  exportExpensesCsv,
  getCoverage,
  getDashboardData,
  getProfitSummary,
  getSalesSummary,
  type AnalyticsCoverage,
  type AnalystAnswer,
  type DashboardData,
  type InventoryItem,
  type ProfitTrendPoint,
  type ProfitSummary,
  type SalesSummary,
} from "./api"
import { AnalystChatPanel } from "./AnalystChatPanel"
import { useCommerceAuth } from "./useCommerceAuth"
import { ProductImportPanel } from "./ProductImportPanel"
import { SalesImportPanel } from "./SalesImportPanel"
import { RefundImportPanel } from "./RefundImportPanel"
import { ExpenseImportPanel } from "./ExpenseImportPanel"
import { InventoryImportPanel } from "./InventoryImportPanel"
import { InventoryStocktakePanel } from "./InventoryStocktakePanel"
import { CustomerPanel } from "./CustomerPanel"
import { AnalystAuditPanel } from "./AnalystAuditPanel"
import { IdentityScreen } from "./IdentityScreen"
import { TeamPanel } from "./TeamPanel"
import { WorkspacePreferencesPanel } from "./WorkspacePreferencesPanel"
import { InvitationAcceptance } from "./InvitationAcceptance"
import "./App.css"

type DateRange = { start: string; end: string }

function previousPeriod(range: DateRange, coverageStart: string | null): DateRange | null {
  if (!coverageStart) return null
  const inclusiveDays = Math.floor(
    (Date.parse(`${range.end}T00:00:00Z`) - Date.parse(`${range.start}T00:00:00Z`)) / 86_400_000,
  ) + 1
  const end = shiftDate(range.start, -1)
  const start = shiftDate(end, -(inclusiveDays - 1))
  return start >= coverageStart ? { start, end } : null
}

function shiftDate(value: string, offset: number): string {
  const date = new Date(`${value}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0, 10)
}

function currentDateInTimezone(timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date())
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value ?? ""
  return `${part("year")}-${part("month")}-${part("day")}`
}

function monthStart(value: string, monthOffset = 0): string {
  const date = new Date(`${value.slice(0, 7)}-01T00:00:00Z`)
  date.setUTCMonth(date.getUTCMonth() + monthOffset)
  return date.toISOString().slice(0, 10)
}

function currencyValue(value: string | number, currency: string): string {
  const amount = Number(value)
  try {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(amount)
  } catch {
    return `${currency} ${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(amount)}`
  }
}

function compactValue(value: number, currency: string): string {
  return `${currency} ${new Intl.NumberFormat("en-IN", {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value)}`
}

function shortDate(value: string): string {
  return new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" })
    .format(new Date(`${value}T00:00:00Z`))
}

function fullDate(value: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${value}T00:00:00Z`))
}

function Glyph({ name }: { name: "overview" | "sales" | "inventory" | "customers" | "spark" | "arrow" }) {
  const paths = {
    overview: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></>,
    sales: <><path d="M4 19V5" /><path d="M4 19h17" /><path d="m7 15 4-4 3 2 6-7" /><path d="M16 6h4v4" /></>,
    inventory: <><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 12 9 5 9-5" /><path d="m3 16 9 5 9-5" /></>,
    customers: <><circle cx="9" cy="8" r="3.5" /><path d="M3 20c.5-3.2 2.5-5 6-5s5.5 1.8 6 5" /><path d="M16 5.5a3.5 3.5 0 0 1 0 6.8M17 15c2.3.6 3.6 2.2 4 5" /></>,
    spark: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" /><path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z" /></>,
    arrow: <><path d="M5 12h14" /><path d="m13 6 6 6-6 6" /></>,
  }
  return <svg aria-hidden="true" viewBox="0 0 24 24" className="glyph" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>
}

type FinancialChartPoint = { date: string; amount: string }

function FinancialTrendChart({
  points,
  currency,
  metric,
  emptyMessage,
}: {
  points: FinancialChartPoint[]
  currency: string
  metric: string
  emptyMessage: string
}) {
  const values = points.map((point) => Number(point.amount))
  if (points.length === 0) {
    return <div className="chart-empty">{emptyMessage}</div>
  }

  const width = 760
  const height = 250
  const left = 70
  const right = 18
  const top = 18
  const bottom = 36
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const minValue = Math.min(...values, 0)
  const maxValue = Math.max(...values, 0)
  const max = minValue === maxValue ? maxValue + 1 : maxValue
  const valueRange = max - minValue
  const zeroY = top + (max / valueRange) * plotHeight
  const pointsOnChart = values.map((value, index) => {
    const x = left + (values.length === 1 ? plotWidth / 2 : (index / (values.length - 1)) * plotWidth)
    const y = top + ((max - value) / valueRange) * plotHeight
    return { x, y, value, date: points[index].date }
  })
  const line = pointsOnChart.map(({ x, y }) => `${x},${y}`).join(" ")
  const area = `${left},${zeroY} ${line} ${left + plotWidth},${zeroY}`
  const labels = [points[0], points[Math.floor((points.length - 1) / 2)], points[points.length - 1]]

  return (
    <div className="chart-wrap">
      <svg className="sales-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Daily ${metric.toLowerCase()} in ${currency}`}>
        <defs>
          <linearGradient id="sales-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#6b5ce7" stopOpacity=".22" />
            <stop offset="100%" stopColor="#6b5ce7" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 1, 2, 3].map((step) => {
          const y = top + (plotHeight / 3) * step
          const value = max - (valueRange * step) / 3
          return (
            <g key={step}>
              <line x1={left} x2={width - right} y1={y} y2={y} className="chart-grid" />
              <text x={left - 12} y={y + 4} textAnchor="end" className="chart-axis-label">{compactValue(value, currency)}</text>
            </g>
          )
        })}
        <polygon points={area} fill="url(#sales-fill)" />
        <line x1={left} x2={width - right} y1={zeroY} y2={zeroY} className="chart-zero" />
        <polyline points={line} fill="none" className="chart-line" />
        {pointsOnChart.filter((_, index) => index === 0 || index === pointsOnChart.length - 1 || index % 5 === 0).map((point) => (
          <circle key={point.date} cx={point.x} cy={point.y} r="3.5" className="chart-point">
            <title>{`${fullDate(point.date)} · ${metric}: ${currencyValue(point.value, currency)}`}</title>
          </circle>
        ))}
        {labels.map((point, index) => {
          const x = index === 0 ? left : index === 1 ? left + plotWidth / 2 : left + plotWidth
          return <text key={`${point.date}-${index}`} x={x} y={height - 8} textAnchor={index === 0 ? "start" : index === 2 ? "end" : "middle"} className="chart-axis-label">{shortDate(point.date)}</text>
        })}
      </svg>
    </div>
  )
}

function statusLabel(status: InventoryItem["status"]): string {
  return {
    out_of_stock: "Out of stock",
    no_recent_demand: "No recent demand",
    low_stock: "Low stock",
    healthy: "Healthy",
  }[status]
}

function App() {
  const identity = useCommerceAuth()
  const credentials = useMemo(() => ({
    accessToken: identity.accessToken,
    organizationId: identity.organizationId,
  }), [identity.accessToken, identity.organizationId])
  const [coverage, setCoverage] = useState<AnalyticsCoverage | null>(null)
  const [report, setReport] = useState<DashboardData | null>(null)
  const [comparisonReport, setComparisonReport] = useState<{
    sales: SalesSummary
    profit: ProfitSummary
  } | null>(null)
  const [comparisonPeriod, setComparisonPeriod] = useState<DateRange | null>(null)
  const [startDate, setStartDate] = useState("")
  const [endDate, setEndDate] = useState("")
  const [currency, setCurrency] = useState("")
  const [trendMode, setTrendMode] = useState<"sales" | "profit">("sales")
  const [loading, setLoading] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [exportingRefunds, setExportingRefunds] = useState(false)
  const [exportingExpenses, setExportingExpenses] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [analystAnswer, setAnalystAnswer] = useState<AnalystAnswer | null>(null)
  const [dataRefreshKey, setDataRefreshKey] = useState(0)
  const requestController = useRef<AbortController | null>(null)

  const refreshAfterImport = useCallback(() => {
    setDataRefreshKey((value) => value + 1)
  }, [])

  const loadDashboard = useCallback(async (
    range: DateRange,
    inventoryAsOf: string | null,
    compareRange: DateRange | null = null,
  ) => {
    requestController.current?.abort()
    const controller = new AbortController()
    requestController.current = controller
    setLoading(true)
    setError(null)
    setComparisonReport(null)
    setComparisonPeriod(compareRange)
    try {
      const [dashboardResult, comparisonResult] = await Promise.allSettled([
        getDashboardData(range.start, range.end, inventoryAsOf, credentials, controller.signal),
        compareRange
          ? Promise.all([
            getSalesSummary(compareRange.start, compareRange.end, credentials, controller.signal),
            getProfitSummary(compareRange.start, compareRange.end, credentials, controller.signal),
          ]).then(([sales, profit]) => ({ sales, profit }))
          : Promise.resolve(null),
      ])
      if (dashboardResult.status === "rejected") throw dashboardResult.reason
      setReport(dashboardResult.value)
      setComparisonReport(
        comparisonResult.status === "fulfilled" ? comparisonResult.value : null,
      )
    } catch (cause) {
      if (!(cause instanceof Error && cause.name === "AbortError")) {
        setError(cause instanceof Error ? cause.message : "Could not load dashboard data.")
      }
    } finally {
      if (requestController.current === controller) setLoading(false)
    }
  }, [credentials])

  useEffect(() => {
    if (identity.status !== "authenticated" || !identity.organizationId) return
    const controller = new AbortController()
    async function initialize() {
      setLoading(true)
      setCoverage(null)
      setReport(null)
      setComparisonReport(null)
      setCurrency("")
      setError(null)
      setAnalystAnswer(null)
      try {
        const available = await getCoverage(credentials, controller.signal)
        if (controller.signal.aborted) return
        setCoverage(available)
        if (!available.reporting_start_date || !available.reporting_end_date) {
          setLoading(false)
          return
        }
        const reportingTimezone = identity.organizations.find(
          (organization) => organization.organization_id === identity.organizationId,
        )?.reporting_timezone ?? "UTC"
        const today = currentDateInTimezone(reportingTimezone)
        const end = available.reporting_end_date < today ? available.reporting_end_date : today
        if (end < available.reporting_start_date) {
          setLoading(false)
          setError("No recorded activity is available up to today in this workspace's reporting time zone.")
          return
        }
        const start = [available.reporting_start_date, shiftDate(end, -29)].sort().at(-1)!
        setStartDate(start)
        setEndDate(end)
        const range = { start, end }
        await loadDashboard(range, available.inventory_as_of, previousPeriod(range, available.reporting_start_date))
      } catch (cause) {
        if (!(cause instanceof Error && cause.name === "AbortError")) {
          setError(cause instanceof Error ? cause.message : "Could not load dashboard data.")
          setLoading(false)
        }
      }
    }
    void initialize()
    return () => {
      controller.abort()
      requestController.current?.abort()
    }
  }, [credentials, dataRefreshKey, identity.organizationId, identity.organizations, identity.status, loadDashboard])

  const chosenCurrency = currency || report?.summary.metrics_by_currency[0]?.currency || coverage?.currencies[0] || "INR"
  const metric = report?.summary.metrics_by_currency.find((item) => item.currency === chosenCurrency)
  const profitMetric = report?.profit.metrics_by_currency.find((item) => item.currency === chosenCurrency)
  const expensesByCategory = useMemo(
    () => (report?.profit.expenses_by_category ?? [])
      .filter((item) => item.currency === chosenCurrency)
      .sort((left, right) => Math.abs(Number(right.amount)) - Math.abs(Number(left.amount)) || left.category.localeCompare(right.category)),
    [report, chosenCurrency],
  )
  const comparisonMetric = comparisonReport?.sales.metrics_by_currency.find((item) => item.currency === chosenCurrency)
  const comparisonProfitMetric = comparisonReport?.profit.metrics_by_currency.find((item) => item.currency === chosenCurrency)
  const revenueGrowthPct = comparisonMetric && Number(comparisonMetric.net_sales) > 0
    ? ((Number(metric?.net_sales ?? 0) / Number(comparisonMetric.net_sales)) - 1) * 100
    : null
  const operatingProfitChange = comparisonReport && (profitMetric || comparisonProfitMetric)
    ? Number(profitMetric?.operating_profit ?? 0) - Number(comparisonProfitMetric?.operating_profit ?? 0)
    : null
  const trend = useMemo(
    () => report?.trend.filter((point) => point.currency === chosenCurrency) ?? [],
    [report, chosenCurrency],
  )
  const profitTrend = useMemo<ProfitTrendPoint[]>(
    () => report?.profitTrend.filter((point) => point.currency === chosenCurrency) ?? [],
    [report, chosenCurrency],
  )
  const financialTrend = useMemo<FinancialChartPoint[]>(
    () => trendMode === "sales"
      ? trend.map((point) => ({ date: point.date, amount: point.net_sales }))
      : profitTrend.map((point) => ({ date: point.date, amount: point.operating_profit })),
    [trend, trendMode, profitTrend],
  )
  const products = useMemo(
    () => report?.products.filter((product) => product.currency === chosenCurrency) ?? [],
    [report, chosenCurrency],
  )
  const inventoryItems = useMemo(() => {
    const rank: Record<InventoryItem["status"], number> = {
      out_of_stock: 0,
      low_stock: 1,
      healthy: 2,
      no_recent_demand: 3,
    }
    return [...(report?.inventory.items ?? [])].sort((a, b) => {
      const priority = rank[a.status] - rank[b.status]
      if (priority !== 0) return priority
      return (a.days_of_cover ?? Number.POSITIVE_INFINITY) - (b.days_of_cover ?? Number.POSITIVE_INFINITY)
    })
  }, [report])
  const lowStockCount = inventoryItems.filter((item) => item.status === "low_stock" || item.status === "out_of_stock").length
  const avgOrderValue = metric && metric.orders_count > 0 ? Number(metric.net_sales) / metric.orders_count : 0

  async function downloadSalesReport() {
    const exportStart = report?.summary.start_date
    const exportEnd = report?.summary.end_date
    if (!exportStart || !exportEnd || exporting) return
    setExporting(true)
    setExportError(null)
    try {
      const blob = await exportSalesCsv(exportStart, exportEnd, credentials)
      const url = URL.createObjectURL(blob)
      const link = document.createElement("a")
      link.href = url
      link.download = `commerceos-sales-${exportStart}-to-${exportEnd}.csv`
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "Could not export the sales report.")
    } finally {
      setExporting(false)
    }
  }

  async function downloadRefundReport() {
    const exportStart = report?.summary.start_date
    const exportEnd = report?.summary.end_date
    if (!exportStart || !exportEnd || exportingRefunds) return
    setExportingRefunds(true)
    setExportError(null)
    try {
      const blob = await exportRefundsCsv(exportStart, exportEnd, credentials)
      const url = URL.createObjectURL(blob)
      const link = document.createElement("a")
      link.href = url
      link.download = `commerceos-refunds-${exportStart}-to-${exportEnd}.csv`
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "Could not export the refund ledger.")
    } finally {
      setExportingRefunds(false)
    }
  }

  async function downloadExpenseReport() {
    const exportStart = report?.summary.start_date
    const exportEnd = report?.summary.end_date
    if (!exportStart || !exportEnd || exportingExpenses) return
    setExportingExpenses(true)
    setExportError(null)
    try {
      const blob = await exportExpensesCsv(exportStart, exportEnd, credentials)
      const url = URL.createObjectURL(blob)
      const link = document.createElement("a")
      link.href = url
      link.download = `commerceos-expenses-${exportStart}-to-${exportEnd}.csv`
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "Could not export the expense ledger.")
    } finally {
      setExportingExpenses(false)
    }
  }

  function applyRange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!coverage?.reporting_end_date || !startDate || !endDate) return
    if (startDate > endDate) {
      setError("Start date must be on or before end date.")
      return
    }
    const today = currentDateInTimezone(activeOrganization?.reporting_timezone ?? "UTC")
    if (endDate > today) {
      setError("The reporting period cannot include future dates.")
      return
    }
    if (startDate < (coverage.reporting_start_date ?? startDate) || endDate > (coverage.reporting_end_date ?? endDate)) {
      setError("Choose dates inside the available data period.")
      return
    }
    const range = { start: startDate, end: endDate }
    void loadDashboard(range, coverage.inventory_as_of, previousPeriod(range, coverage.reporting_start_date))
  }

  function applyPreset(preset: 7 | 30 | 90 | "all" | "current-month" | "previous-month" | "year-to-date") {
    if (!coverage?.reporting_start_date || !coverage.reporting_end_date) return
    const timezone = activeOrganization?.reporting_timezone ?? "UTC"
    const today = currentDateInTimezone(timezone)
    const end = coverage.reporting_end_date < today ? coverage.reporting_end_date : today
    let start: string
    let presetEnd = end
    if (preset === "all") {
      start = coverage.reporting_start_date
    } else if (preset === "current-month") {
      start = monthStart(today)
    } else if (preset === "previous-month") {
      const currentMonthStart = monthStart(today)
      start = monthStart(today, -1)
      presetEnd = shiftDate(currentMonthStart, -1)
    } else if (preset === "year-to-date") {
      start = `${today.slice(0, 4)}-01-01`
    } else {
      start = shiftDate(end, -(preset - 1))
    }
    if (start < coverage.reporting_start_date) start = coverage.reporting_start_date
    if (presetEnd > end) presetEnd = end
    if (presetEnd < start) {
      setError("There is no data available for that reporting period.")
      return
    }
    setStartDate(start)
    setEndDate(presetEnd)
    const range = { start, end: presetEnd }
    void loadDashboard(range, coverage.inventory_as_of, previousPeriod(range, coverage.reporting_start_date))
  }

  const selectedRangeLabel = startDate && endDate ? `${shortDate(startDate)} – ${shortDate(endDate)}, ${endDate.slice(0, 4)}` : "Loading date range"
  const activeOrganization = identity.organizations.find(
    (organization) => organization.organization_id === identity.organizationId,
  )
  const maxReportDate = coverage?.reporting_end_date
    ? (coverage.reporting_end_date < currentDateInTimezone(activeOrganization?.reporting_timezone ?? "UTC")
      ? coverage.reporting_end_date
      : currentDateInTimezone(activeOrganization?.reporting_timezone ?? "UTC"))
    : undefined

  const acceptingInvitation = window.location.pathname === "/accept-invitation"
    && (identity.status === "authenticated" || identity.status === "onboarding")
  if (acceptingInvitation) return <InvitationAcceptance />

  if (identity.status !== "authenticated") {
    return <IdentityScreen />
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview" aria-label="CommerceOS overview">
          <span className="brand-mark"><span /></span>
          <span className="brand-name">commerce<span>os</span></span>
        </a>
        <div className="workspace-label">WORKSPACE</div>
        <div className="workspace-card">
          <span className="workspace-avatar">{activeOrganization?.name.slice(0, 1).toUpperCase() ?? "W"}</span>
          <span className="workspace-copy">
            {identity.organizations.length > 1 ? (
              <select
                aria-label="Active organization"
                className="workspace-select"
                value={identity.organizationId ?? ""}
                onChange={(event) => identity.selectOrganization(event.target.value)}
              >
                {identity.organizations.map((organization) => (
                  <option key={organization.organization_id} value={organization.organization_id}>
                    {organization.name}
                  </option>
                ))}
              </select>
            ) : <strong>{activeOrganization?.name ?? "Workspace"}</strong>}
            <small>{activeOrganization?.role ?? "Organization"} access</small>
          </span>
        </div>
        <div className="nav-label">ANALYZE</div>
        <nav className="side-nav" aria-label="Dashboard sections">
          <a className="nav-item active" href="#overview"><Glyph name="overview" /><span>Overview</span></a>
          <a className="nav-item" href="#sales"><Glyph name="sales" /><span>Sales</span></a>
          <a className="nav-item" href="#inventory"><Glyph name="inventory" /><span>Inventory</span></a>
          <a className="nav-item" href="#assistant"><Glyph name="spark" /><span>Analyst</span></a>
        </nav>
        {(activeOrganization?.role === "owner" || activeOrganization?.role === "admin") && (
          <>
            <div className="nav-label">MANAGE</div>
            <nav className="side-nav" aria-label="Workspace management">
              <a className="nav-item" href="#customers"><Glyph name="customers" /><span>Customers</span></a>
              <a className="nav-item" href="#refunds"><Glyph name="sales" /><span>Refunds</span></a>
              <a className="nav-item" href="#expenses"><Glyph name="sales" /><span>Expenses</span></a>
            <a className="nav-item" href="#team"><Glyph name="customers" /><span>Team</span></a>
              {activeOrganization?.role === "owner" && (
                <a className="nav-item" href="#workspace-settings"><Glyph name="spark" /><span>Settings</span></a>
              )}
              {activeOrganization?.role === "owner" && (
                <a className="nav-item" href="#audits"><Glyph name="spark" /><span>Audits</span></a>
              )}
            </nav>
          </>
        )}
        <div className="sidebar-bottom">
          <div className="connection-indicator"><span className={error ? "connection-down" : ""} /> {error ? "API unavailable" : report ? "API connected" : loading ? "Connecting…" : "API idle"}</div>
          <div className="sidebar-footnote">CommerceOS<br />Analytics workspace</div>
        </div>
      </aside>

      <main className="main-content" id="overview">
        <header className="topbar">
          <div className="breadcrumb"><span>Workspace</span><span className="breadcrumb-divider">/</span><strong>Overview</strong></div>
          <div className="topbar-right">
            {identity.organizations.length > 1 && (
              <label className="mobile-org-switch">
                <span className="sr-only">Active organization</span>
                <select
                  aria-label="Active organization"
                  value={identity.organizationId ?? ""}
                  onChange={(event) => identity.selectOrganization(event.target.value)}
                >
                  {identity.organizations.map((organization) => (
                    <option key={organization.organization_id} value={organization.organization_id}>
                      {organization.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <span className={`sample-badge ${activeOrganization?.data_mode === "live" ? "live-workspace-badge" : ""}`}>
              <span />{activeOrganization?.data_mode === "demo" ? "Demo Data · synthetic" : "Real Business Data"}
            </span>
            <div className="identity-user">
              <div className="user-avatar">{identity.displayName.slice(0, 1).toUpperCase()}</div>
              <span>{identity.displayName}</span>
            </div>
            <button className="signout-button" type="button" onClick={() => void identity.signOut()}>Sign out</button>
          </div>
        </header>

        <div className="page-content">
          <section className="page-heading">
            <div>
              <div className="eyebrow">COMMERCE INTELLIGENCE</div>
              <h1>Commerce overview<span className="heading-period">.</span></h1>
              <p className="page-subtitle">A clear view of sales performance and inventory health.</p>
            </div>
            <div className="period-summary"><span className="period-icon"><Glyph name="sales" /></span><span><small>DATA PERIOD</small><strong>{selectedRangeLabel}</strong></span></div>
          </section>

          <section className="filter-bar" aria-label="Dashboard filters">
            <div className="filter-title"><span className="filter-icon"><Glyph name="overview" /></span><span>Reporting period</span></div>
            <div className="preset-group" role="group" aria-label="Quick date ranges">
              <button type="button" onClick={() => applyPreset(7)}>7 days</button>
              <button type="button" onClick={() => applyPreset(30)}>30 days</button>
              <button type="button" onClick={() => applyPreset(90)}>90 days</button>
              <button type="button" onClick={() => applyPreset("current-month")}>This month</button>
              <button type="button" onClick={() => applyPreset("previous-month")}>Previous month</button>
              <button type="button" onClick={() => applyPreset("year-to-date")}>This year</button>
              <button type="button" onClick={() => applyPreset("all")}>All data</button>
            </div>
            <form className="date-form" onSubmit={applyRange}>
              <label className="date-input"><span>From</span><input aria-label="Start date" type="date" value={startDate} min={coverage?.reporting_start_date ?? undefined} max={endDate || maxReportDate} onChange={(event) => setStartDate(event.target.value)} /></label>
              <span className="date-arrow">→</span>
              <label className="date-input"><span>To</span><input aria-label="End date" type="date" value={endDate} min={startDate || coverage?.reporting_start_date || undefined} max={maxReportDate} onChange={(event) => setEndDate(event.target.value)} /></label>
              <button className="apply-button" type="submit" disabled={loading || !coverage?.reporting_end_date}>Apply</button>
              <button className="export-button" type="button" onClick={() => void downloadSalesReport()} disabled={loading || exporting || !report}>
                {exporting ? "Exporting…" : "Export CSV"}
              </button>
              <button className="export-button" type="button" onClick={() => void downloadRefundReport()} disabled={loading || exportingRefunds || !report}>
                {exportingRefunds ? "Exporting…" : "Export refunds"}
              </button>
              {(activeOrganization?.role === "owner" || activeOrganization?.role === "admin") && (
                <button className="export-button" type="button" onClick={() => void downloadExpenseReport()} disabled={loading || exportingExpenses || !report}>
                  {exportingExpenses ? "Exporting…" : "Export expenses"}
                </button>
              )}
            </form>
          </section>

          {exportError && <div className="export-error" role="alert">{exportError}</div>}

          {error && <div className="error-banner" role="alert"><span>{error}</span><button type="button" onClick={() => coverage?.reporting_end_date ? void loadDashboard({ start: startDate, end: endDate }, coverage.inventory_as_of, previousPeriod({ start: startDate, end: endDate }, coverage.reporting_start_date)) : window.location.reload()}>Retry</button></div>}

          {!loading && !error && coverage && !coverage.reporting_end_date && (
            <div className="empty-banner"><span className="empty-icon"><Glyph name="spark" /></span><div><strong>No Data Available</strong><p>{activeOrganization?.data_mode === "demo" ? "Run the synthetic seed command to load the local demo dataset." : "Import Required: upload your sales CSV to see business performance here."}</p></div></div>
          )}

          <section className="metric-grid" aria-label="Sales and gross profit summary">
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Gross sales</span><span className="metric-icon blue"><Glyph name="sales" /></span></div>
              <div className="metric-value">{metric ? currencyValue(metric.gross_sales, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">Price × quantity · before discounts</div>
            </article>
            <article className="metric-card metric-card-primary">
              <div className="metric-top"><span className="metric-label">Net sales</span><span className="metric-icon purple"><Glyph name="sales" /></span></div>
              <div className="metric-value">{metric ? currencyValue(metric.net_sales, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">After discounts and refunds processed in this period</div>
              <div className="metric-accent-line" />
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Discounts</span><span className="metric-icon amber"><Glyph name="sales" /></span></div>
              <div className="metric-value">{metric ? currencyValue(metric.discounts, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">Applied to completed order lines</div>
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Orders</span><span className="metric-icon blue"><span className="metric-symbol">↗</span></span></div>
              <div className="metric-value">{metric ? new Intl.NumberFormat("en-IN").format(metric.orders_count) : loading ? "—" : "0"}</div>
              <div className="metric-caption">Completed in selected period</div>
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Units sold</span><span className="metric-icon green"><Glyph name="inventory" /></span></div>
              <div className="metric-value">{metric ? new Intl.NumberFormat("en-IN").format(metric.units_sold) : loading ? "—" : "0"}</div>
              <div className="metric-caption">Across all products</div>
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Avg. order value</span><span className="metric-icon amber"><Glyph name="spark" /></span></div>
              <div className="metric-value">{metric ? currencyValue(avgOrderValue, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">Net sales ÷ completed orders</div>
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Gross profit</span><span className="metric-icon green"><Glyph name="sales" /></span></div>
              <div className="metric-value">{profitMetric ? currencyValue(profitMetric.gross_profit, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">
                {profitMetric?.gross_margin_pct === null
                  ? "Gross margin unavailable"
                  : profitMetric
                    ? `${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 }).format(Number(profitMetric.gross_margin_pct))}% gross margin · before operating expenses`
                    : "After cost of goods sold"}
              </div>
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Operating expenses</span><span className="metric-icon amber"><Glyph name="sales" /></span></div>
              <div className="metric-value">{profitMetric ? currencyValue(profitMetric.operating_expenses, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">Source-recorded amounts in this period</div>
            </article>
            <article className="metric-card metric-card-primary">
              <div className="metric-top"><span className="metric-label">Operating profit</span><span className="metric-icon purple"><Glyph name="sales" /></span></div>
              <div className="metric-value">{profitMetric ? currencyValue(profitMetric.operating_profit, chosenCurrency) : loading ? "—" : currencyValue(0, chosenCurrency)}</div>
              <div className="metric-caption">Gross profit minus recorded operating expenses</div>
              <div className={`metric-comparison ${operatingProfitChange === null ? "" : operatingProfitChange > 0 ? "positive" : operatingProfitChange < 0 ? "negative" : "neutral"}`}>
                {!comparisonPeriod
                  ? "Prior period unavailable"
                  : comparisonReport === null
                    ? "Comparison data unavailable"
                    : operatingProfitChange === null
                      ? "No comparable currency data"
                      : operatingProfitChange === 0
                        ? "No change vs prior period"
                        : `${operatingProfitChange > 0 ? "+" : "−"}${currencyValue(Math.abs(operatingProfitChange), chosenCurrency)} vs prior period`}
              </div>
              <div className="metric-accent-line" />
            </article>
            <article className="metric-card">
              <div className="metric-top"><span className="metric-label">Revenue growth</span><span className="metric-icon blue"><Glyph name="sales" /></span></div>
              <div className="metric-value">
                {loading ? "—" : revenueGrowthPct === null ? "—" : `${revenueGrowthPct > 0 ? "+" : ""}${revenueGrowthPct.toFixed(1)}%`}
              </div>
              <div className="metric-caption">
                {!comparisonPeriod
                  ? "Earlier comparison period unavailable"
                  : comparisonReport === null
                    ? "Comparison data unavailable"
                    : !comparisonMetric || Number(comparisonMetric.net_sales) <= 0
                      ? "No positive sales comparison base"
                      : `Compared with ${shortDate(comparisonPeriod.start)} – ${shortDate(comparisonPeriod.end)}`}
              </div>
            </article>
          </section>

          <section className="content-grid">
            <article className="panel sales-panel" id="sales">
              <div className="panel-heading">
                <div><div className="panel-title-row"><h2>{trendMode === "sales" ? "Sales trend" : "Operating profit trend"}</h2><span className="panel-badge">DAILY</span></div><p>{trendMode === "sales" ? "Net sales movement across the selected period." : "Daily operating profit after recorded expenses."}</p></div>
                <div className="trend-panel-controls">
                  <div className="trend-mode" role="group" aria-label="Trend metric">
                    <button type="button" aria-pressed={trendMode === "sales"} onClick={() => setTrendMode("sales")}>Sales</button>
                    <button type="button" aria-pressed={trendMode === "profit"} onClick={() => setTrendMode("profit")}>Operating profit</button>
                  </div>
                  {coverage && coverage.currencies.length > 1 ? (
                    <label className="currency-select"><span>Currency</span><select value={chosenCurrency} onChange={(event) => setCurrency(event.target.value)}>{coverage.currencies.map((item) => <option key={item}>{item}</option>)}</select></label>
                  ) : <span className="currency-pill">{chosenCurrency}</span>}
                </div>
              </div>
              {loading && !report
                ? <div className="chart-skeleton" aria-label="Loading financial trend"><span /><span /><span /></div>
                : <FinancialTrendChart
                  points={financialTrend}
                  currency={chosenCurrency}
                  metric={trendMode === "sales" ? "Net sales" : "Operating profit"}
                  emptyMessage={trendMode === "sales" ? "No completed sales in this date range." : "No financial activity in this date range."}
                />}
              <div className="chart-legend"><span className="legend-dot" />{trendMode === "sales" ? "Net sales" : "Operating profit"}<span className="chart-period">{startDate && endDate ? `${shortDate(startDate)} — ${shortDate(endDate)}` : ""}</span></div>
            </article>

            <article className="panel inventory-summary" id="inventory">
              <div className="panel-heading">
                <div><div className="panel-title-row"><h2>Inventory health</h2></div><p>Latest available stock snapshot.</p></div>
                <span className="inventory-date">{report?.inventory.as_of ? shortDate(report.inventory.as_of) : "—"}</span>
              </div>
              <div className="inventory-overview">
                <div className="inventory-total"><strong>{report ? new Intl.NumberFormat("en-IN").format(inventoryItems.length) : "—"}</strong><span>Products tracked</span></div>
                <div className="inventory-risk"><span className="risk-number">{report ? lowStockCount : "—"}</span><span className="risk-copy"><strong>Need attention</strong><small>At or below {report?.inventory.low_stock_days ?? 7} days of cover</small></span></div>
              </div>
              <div className="inventory-meter" role="img" aria-label={report ? `${inventoryItems.length - lowStockCount} of ${inventoryItems.length} products are not low or out of stock` : "Inventory summary loading"}>
                <span className="meter-healthy" style={{ width: `${report && inventoryItems.length ? ((inventoryItems.length - lowStockCount) / inventoryItems.length) * 100 : 0}%` }} />
                <span className="meter-risk" style={{ width: `${report && inventoryItems.length ? (lowStockCount / inventoryItems.length) * 100 : 0}%` }} />
              </div>
              <div className="inventory-foot"><span><i className="status-dot healthy-dot" />Healthy</span><strong>{report ? inventoryItems.length - lowStockCount : "—"}</strong><span><i className="status-dot risk-dot" />At risk</span><strong>{report ? lowStockCount : "—"}</strong></div>
              <a className="text-link" href="#inventory-table">View stock details <Glyph name="arrow" /></a>
            </article>
          </section>

          <section className="lower-grid">
            <article className="panel table-panel">
              <div className="panel-heading table-heading">
                <div><div className="panel-title-row"><h2>Top products</h2><span className="panel-badge">BY NET SALES</span></div><p>Best-performing products in this period.</p></div>
                <span className="table-period">{startDate && endDate ? `${shortDate(startDate)} – ${shortDate(endDate)}` : ""}</span>
              </div>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>PRODUCT</th><th>UNITS</th><th>ORDERS</th><th className="align-right">NET SALES</th></tr></thead>
                  <tbody>
                    {products.map((product, index) => (
                      <tr key={`${product.currency}-${product.product_id}`}>
                        <td><div className="product-cell"><span className={`product-rank rank-${index + 1}`}>{String(index + 1).padStart(2, "0")}</span><span className="product-copy"><strong>{product.product_name}</strong><small>{product.sku} · {product.category}</small></span></div></td>
                        <td>{new Intl.NumberFormat("en-IN").format(product.units_sold)}</td>
                        <td>{new Intl.NumberFormat("en-IN").format(product.orders_count)}</td>
                        <td className="align-right sales-cell">{currencyValue(product.net_sales, chosenCurrency)}</td>
                      </tr>
                    ))}
                    {!loading && products.length === 0 && <tr><td colSpan={4} className="table-empty">No product sales for this period.</td></tr>}
                    {loading && !report && <tr><td colSpan={4} className="table-empty">Loading product performance…</td></tr>}
                  </tbody>
                </table>
              </div>
              <div className="table-footer"><span>Ranked by net sales</span><span>{products.length} products</span></div>
            </article>

            <article className="panel stock-panel" id="inventory-table">
              <div className="panel-heading table-heading">
                <div><div className="panel-title-row"><h2>Stock watch</h2></div><p>Availability and recent demand.</p></div>
                <span className="stock-watch-count">{report ? `${lowStockCount} flagged` : "—"}</span>
              </div>
              <div className="stock-list">
                {inventoryItems.map((item) => (
                  <div className="stock-row" key={`${item.store_id}-${item.product_id}`}>
                    <div className="stock-product"><span className={`stock-status status-${item.status}`} /><span><strong>{item.product_name}</strong><small>{item.sku}</small></span></div>
                    <div className="stock-quantity"><strong>{new Intl.NumberFormat("en-IN").format(item.available_units)}</strong><small>available</small></div>
                    <div className="stock-cover"><strong>{item.days_of_cover === null ? "—" : `${item.days_of_cover}d`}</strong><small>{statusLabel(item.status)}</small></div>
                  </div>
                ))}
                {loading && !report && <div className="stock-empty">Loading stock levels…</div>}
                {!loading && inventoryItems.length === 0 && <div className="stock-empty">No inventory snapshots available.</div>}
              </div>
              <div className="stock-note"><span className="note-mark">i</span><span>Cover uses the latest snapshot and 30-day completed sales.</span></div>
            </article>
          </section>

          <article className="panel table-panel expense-breakdown-panel">
            <div className="panel-heading table-heading">
              <div><div className="panel-title-row"><h2>Expenses by category</h2><span className="panel-badge">{chosenCurrency}</span></div><p>Recorded amounts in the selected reporting period.</p></div>
              <span className="table-period">{startDate && endDate ? `${shortDate(startDate)} – ${shortDate(endDate)}` : ""}</span>
            </div>
            <div className="table-wrap">
              <table>
                <thead><tr><th>CATEGORY</th><th className="align-right">SIGNED TOTAL</th></tr></thead>
                <tbody>
                  {expensesByCategory.map((item) => (
                    <tr key={`${item.currency}-${item.category}`}>
                      <td>{item.category}</td>
                      <td className="align-right sales-cell">{currencyValue(item.amount, chosenCurrency)}</td>
                    </tr>
                  ))}
                  {loading && !report && <tr><td colSpan={2} className="table-empty">Loading expense categories…</td></tr>}
                  {!loading && expensesByCategory.length === 0 && <tr><td colSpan={2} className="table-empty">No recorded expenses in this period.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="table-footer"><span>Credits and corrections reduce category totals</span><span>{expensesByCategory.length} categories</span></div>
          </article>

          <CustomerPanel
            key={`customers-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            refreshKey={dataRefreshKey}
            onImportCommitted={refreshAfterImport}
          />
          {(activeOrganization?.role === "owner" || activeOrganization?.role === "admin") && (
            <TeamPanel
              key={`team-${identity.organizationId ?? "none"}`}
              credentials={credentials}
              currentRole={activeOrganization.role}
            />
          )}
          {activeOrganization?.role === "owner" && (
            <WorkspacePreferencesPanel
              key={`settings-${identity.organizationId ?? "none"}`}
              organization={activeOrganization}
              credentials={credentials}
              onSaved={identity.updateOrganization}
            />
          )}
          <ProductImportPanel
            key={`products-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onImportCommitted={refreshAfterImport}
          />
          <SalesImportPanel
            key={`sales-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onImportCommitted={refreshAfterImport}
          />
          <RefundImportPanel
            key={`refunds-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onImportCommitted={refreshAfterImport}
          />
          <ExpenseImportPanel
            key={`expenses-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onImportCommitted={refreshAfterImport}
          />
          <InventoryImportPanel
            key={`inventory-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onImportCommitted={refreshAfterImport}
          />
          <InventoryStocktakePanel
            key={`stocktakes-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner" || activeOrganization?.role === "admin"}
            onStocktakeCommitted={refreshAfterImport}
          />

          <AnalystChatPanel
            key={`analyst-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            startDate={startDate}
            endDate={endDate}
            onAnswer={setAnalystAnswer}
          />

          <AnalystAuditPanel
            key={`audits-${identity.organizationId ?? "none"}`}
            credentials={credentials}
            enabled={activeOrganization?.role === "owner"}
            lastRunId={analystAnswer?.agent_run_id ?? null}
          />

          <footer className="page-footer"><span>Metrics are calculated from the organization's recorded commerce data.</span><span>{report?.summary.definition ?? "Net sales excludes taxes, shipping, refunds, and operating expenses."}</span></footer>
        </div>
      </main>
    </div>
  )
}

export default App
