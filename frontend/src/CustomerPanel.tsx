import { useEffect, useState, type FormEvent } from "react"
import {
  commitCustomerImport,
  getCustomerImportHistory,
  getCustomerProfile,
  getCustomers,
  previewCustomerImport,
  type ApiCredentials,
  type CustomerDirectoryItem,
  type CustomerDirectoryResponse,
  type CustomerImportHistoryItem,
  type CustomerImportPreview,
  type CustomerImportResult,
  type CustomerProfile,
} from "./api"

type CustomerPanelProps = {
  credentials: ApiCredentials
  enabled: boolean
  refreshKey: number
  onImportCommitted: () => void
}

function formatTimestamp(value: string): string {
  const hasTimezone = value.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(value)
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" })
    .format(new Date(hasTimezone ? value : `${value}Z`))
}

function formatCurrency(value: string | number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 0 })
      .format(Number(value))
  } catch {
    return `${currency} ${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(Number(value))}`
  }
}

function recencyLabel(value: CustomerDirectoryItem["recency"]): string {
  return {
    recent: "Recent · 30 days",
    cooling: "Cooling · 31–90 days",
    dormant: "Dormant · 90+ days",
    no_orders: "No linked orders",
  }[value]
}

function spendLabel(customer: CustomerDirectoryItem): string {
  if (customer.spend_by_currency.length === 0) return "—"
  return customer.spend_by_currency
    .map((value) => formatCurrency(value.net_sales, value.currency))
    .join(" · ")
}

function refundLabel(customer: CustomerDirectoryItem): string {
  return customer.spend_by_currency
    .filter((value) => Number(value.refunds) > 0)
    .map((value) => `${formatCurrency(value.refunds, value.currency)} refunded`)
    .join(" · ")
}

export function CustomerPanel({ credentials, enabled, refreshKey, onImportCommitted }: CustomerPanelProps) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<CustomerImportPreview | null>(null)
  const [result, setResult] = useState<CustomerImportResult | null>(null)
  const [history, setHistory] = useState<CustomerImportHistoryItem[]>([])
  const [directory, setDirectory] = useState<CustomerDirectoryResponse | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [profile, setProfile] = useState<CustomerProfile | null>(null)
  const [search, setSearch] = useState("")
  const [appliedSearch, setAppliedSearch] = useState("")
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(false)
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const [loadedProfileKey, setLoadedProfileKey] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const requestKey = `${credentials.organizationId ?? "none"}:${appliedSearch}:${offset}:${refreshKey}`
  const loading = enabled && loadedKey !== requestKey
  const profileKey = `${credentials.organizationId ?? "none"}:${selectedId ?? "none"}`
  const profileLoading = enabled && selectedId !== null && loadedProfileKey !== profileKey

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getCustomers(credentials, appliedSearch, 50, offset, controller.signal),
      getCustomerImportHistory(credentials, controller.signal),
    ]).then(([items, batches]) => {
      if (controller.signal.aborted) return
      setDirectory(items)
      setHistory(batches)
      setError(null)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load customer data.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoadedKey(requestKey)
    })
    return () => controller.abort()
  }, [credentials, enabled, appliedSearch, offset, refreshKey, requestKey])

  useEffect(() => {
    if (!enabled || !selectedId) {
      return
    }
    const controller = new AbortController()
    void getCustomerProfile(selectedId, credentials, controller.signal).then((item) => {
      if (!controller.signal.aborted) setProfile(item)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load this customer.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoadedProfileKey(profileKey)
    })
    return () => controller.abort()
  }, [credentials, enabled, selectedId, profileKey])

  if (!enabled) return null

  async function runPreview() {
    if (!file || busy) return
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      setPreview(await previewCustomerImport(file, credentials))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not validate the customer CSV.")
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function commitImport() {
    if (!file || !preview?.valid || preview.already_imported || busy) return
    setBusy(true)
    setError(null)
    try {
      const imported = await commitCustomerImport(file, credentials)
      setResult(imported)
      setSelectedId(null)
      onImportCommitted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Customer import could not be committed.")
    } finally {
      setBusy(false)
    }
  }

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setOffset(0)
    setAppliedSearch(search.trim())
  }

  return (
    <section className="panel customer-panel" id="customers" aria-labelledby="customers-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="customers-title">Customer intelligence</h2>
            <span className="panel-badge">OWNER / ADMIN</span>
          </div>
          <p>Search customer records, see linked purchase history, and review actual net sales by currency.</p>
        </div>
        <span className="customer-count">{directory?.total_count ?? (loading ? "…" : 0)} customers</span>
      </div>

      <div className="customer-layout">
        <div className="customer-directory">
          <form className="customer-search" onSubmit={applySearch}>
            <label className="sr-only" htmlFor="customer-search">Search customers</label>
            <input
              id="customer-search"
              maxLength={100}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search name, email, or customer reference"
              value={search}
            />
            <button className="apply-button" type="submit" disabled={loading}>Search</button>
          </form>

          {error && <div className="error-banner import-message" role="alert">{error}</div>}
          <div className="table-wrap customer-table-wrap">
            <table className="data-table customer-table">
              <thead><tr>
                <th>Customer</th><th>Orders</th><th>Lifetime net sales</th><th>Last purchase</th><th>Recency</th>
              </tr></thead>
              <tbody>
                {directory?.items.map((customer) => (
                  <tr key={customer.id} className={selectedId === customer.id ? "customer-row-selected" : ""}>
                    <td>
                      <button className="customer-name-button" type="button" onClick={() => {
                        if (selectedId !== customer.id) {
                          setProfile(null)
                          setSelectedId(customer.id)
                        }
                      }}>
                        <strong>{customer.name}</strong>
                        <small>{customer.customer_ref}{customer.email ? ` · ${customer.email}` : ""}</small>
                      </button>
                    </td>
                    <td>{customer.completed_orders}{customer.repeat_customer ? <span className="repeat-marker">Repeat</span> : ""}</td>
                    <td>{spendLabel(customer)}{refundLabel(customer) && <small className="customer-refund-note">{refundLabel(customer)}</small>}</td>
                    <td>{customer.last_order_at ? formatTimestamp(customer.last_order_at) : "—"}</td>
                    <td><span className={`customer-recency recency-${customer.recency}`}>{recencyLabel(customer.recency)}</span></td>
                  </tr>
                ))}
                {!loading && directory?.items.length === 0 && (
                  <tr><td colSpan={5} className="table-empty">{appliedSearch ? "No matching customers." : "No customer records yet. Import a customer CSV below."}</td></tr>
                )}
                {loading && <tr><td colSpan={5} className="table-empty">Loading customers…</td></tr>}
              </tbody>
            </table>
          </div>
          {directory && directory.total_count > 50 && (
            <div className="customer-pagination">
              <span>{offset + 1}–{Math.min(offset + 50, directory.total_count)} of {directory.total_count}</span>
              <div>
                <button type="button" disabled={offset === 0 || loading} onClick={() => setOffset(Math.max(offset - 50, 0))}>Previous</button>
                <button type="button" disabled={offset + 50 >= directory.total_count || loading} onClick={() => setOffset(offset + 50)}>Next</button>
              </div>
            </div>
          )}

          {selectedId && (
            <div className="customer-profile" aria-live="polite">
              {profileLoading && <p>Loading purchase history…</p>}
              {profile && <>
                <div className="customer-profile-heading">
                  <div><h3>{profile.name}</h3><p>{profile.customer_ref}{profile.email ? ` · ${profile.email}` : ""}</p></div>
                  <button type="button" onClick={() => {
                    setProfile(null)
                    setLoadedProfileKey(null)
                    setSelectedId(null)
                  }}>Close</button>
                </div>
                <p className="customer-profile-summary">
                  {profile.completed_orders} completed orders · {spendLabel(profile)} lifetime net sales
                  {refundLabel(profile) && <> · {refundLabel(profile)}</>}
                </p>
                <div className="customer-order-list">
                  {profile.recent_orders.map((order) => (
                    <div key={`${order.order_ref}-${order.placed_at}`}>
                      <span><strong>{order.order_ref}</strong><small>{order.store_name} · {formatTimestamp(order.placed_at)}</small></span>
                      <span className={`order-status order-${order.status}`}>{order.status}</span>
                      <span className="customer-order-value"><strong>{formatCurrency(order.net_sales, order.currency)}</strong>{Number(order.refunds) > 0 && <small>{formatCurrency(order.refunds, order.currency)} refunded</small>}</span>
                    </div>
                  ))}
                  {!profile.recent_orders.length && <p>No linked orders yet. Add customer_ref to matching sales CSV rows.</p>}
                </div>
              </>}
            </div>
          )}
        </div>

        <aside className="customer-import">
          <h3>Import customers</h3>
          <p>Use your source system’s stable customer reference. Import this file before sales data that uses customer_ref.</p>
          <label className="import-field import-file-field">
            <span>Customer CSV</span>
            <input type="file" accept=".csv,text/csv" disabled={busy} onChange={(event) => {
              setFile(event.target.files?.item(0) ?? null)
              setPreview(null)
              setResult(null)
              setError(null)
            }} />
          </label>
          <p className="import-schema-note">Columns: customer_ref, name, email. Leave email blank if unavailable. Matching references update changed profile details.</p>
          {file && <div className="import-file-name">Selected: {file.name}</div>}
          <button className="apply-button import-button" type="button" disabled={busy || !file} onClick={() => void runPreview()}>
            {busy ? "Working…" : "Preview customers"}
          </button>
          {preview && <div className={`import-preview ${preview.valid ? "import-valid" : "import-invalid"}`}>
            <div className="import-preview-summary">
              <strong>{preview.already_imported ? "This exact file was already imported." : preview.valid ? "Customer CSV is ready." : `CSV has ${preview.error_count} validation error${preview.error_count === 1 ? "" : "s"}.`}</strong>
              <span>{preview.customers_created} new · {preview.customers_updated} changed</span>
            </div>
            {preview.errors.length > 0 && <ul className="import-errors">
              {preview.errors.map((issue, index) => <li key={`${issue.row ?? "file"}-${issue.code}-${index}`}>{issue.row ? `Row ${issue.row}: ` : "File: "}{issue.message}</li>)}
              {preview.error_count > preview.errors.length && <li>Showing the first {preview.errors.length} errors.</li>}
            </ul>}
            {preview.valid && !preview.already_imported && !result && <button className="apply-button import-commit-button" type="button" disabled={busy} onClick={() => void commitImport()}>{busy ? "Importing…" : "Commit customer import"}</button>}
          </div>}
          {result && <div className="import-success" role="status">Added {result.customers_created} customers and updated {result.customers_updated}.</div>}
          <div className="import-history customer-history">
            <div className="import-history-heading"><strong>Recent customer imports</strong><span>{Math.min(history.length, 5)} shown</span></div>
            {history.length === 0 ? <p>No customer imports have been committed.</p> : <ul>
              {history.slice(0, 5).map((batch) => <li key={batch.import_batch_id}>
                <span><strong>{formatTimestamp(batch.created_at)}</strong><small>{batch.input_rows} CSV rows</small></span>
                <span>{batch.customers_created} new · {batch.customers_updated} changed</span>
              </li>)}
            </ul>}
          </div>
        </aside>
      </div>
      <p className="customer-definition">Recency uses completed orders in the workspace timezone: recent ≤30 days, cooling 31–90 days, dormant &gt;90 days. Sales exclude cancelled orders and remain separated by currency. These are descriptive history metrics, not predicted lifetime value.</p>
    </section>
  )
}
