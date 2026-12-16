import { useEffect, useState } from "react"
import {
  commitRefundImport,
  getImportStores,
  getRefundImportHistory,
  getRefundTransactions,
  previewRefundImport,
  type ApiCredentials,
  type ImportStore,
  type RefundImportHistoryItem,
  type RefundImportPreview,
  type RefundImportResult,
  type RefundTransaction,
} from "./api"

type RefundImportPanelProps = {
  credentials: ApiCredentials
  enabled: boolean
  onImportCommitted: () => void
}

function formatTimestamp(value: string): string {
  const hasTimezone = value.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(value)
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" })
    .format(new Date(hasTimezone ? value : `${value}Z`))
}

function formatCurrency(value: string, currency: string): string {
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency }).format(Number(value))
  } catch {
    return `${currency} ${value}`
  }
}

export function RefundImportPanel({ credentials, enabled, onImportCommitted }: RefundImportPanelProps) {
  const [stores, setStores] = useState<ImportStore[]>([])
  const [storeId, setStoreId] = useState("")
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<RefundImportPreview | null>(null)
  const [result, setResult] = useState<RefundImportResult | null>(null)
  const [history, setHistory] = useState<RefundImportHistoryItem[]>([])
  const [transactions, setTransactions] = useState<RefundTransaction[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getImportStores(credentials, controller.signal),
      getRefundImportHistory(credentials, controller.signal),
      getRefundTransactions(credentials, controller.signal),
    ]).then(([nextStores, nextHistory, nextTransactions]) => {
      if (controller.signal.aborted) return
      setStores(nextStores)
      setStoreId((current) => nextStores.some((store) => store.id === current) ? current : nextStores[0]?.id ?? "")
      setHistory(nextHistory)
      setTransactions(nextTransactions)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load refund import data.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [credentials, enabled])

  if (!enabled) return null

  async function runPreview() {
    if (!file || !storeId || busy) return
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      setPreview(await previewRefundImport(storeId, file, credentials))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not validate the refund CSV.")
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function commitImport() {
    if (!file || !storeId || !preview?.valid || preview.already_imported || busy) return
    setBusy(true)
    setError(null)
    let committed = false
    try {
      const imported = await commitRefundImport(storeId, file, credentials)
      setResult(imported)
      onImportCommitted()
      committed = true
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Refund import could not be committed.")
    } finally {
      setBusy(false)
    }
    if (!committed) return
    try {
      const [nextHistory, nextTransactions] = await Promise.all([
        getRefundImportHistory(credentials),
        getRefundTransactions(credentials),
      ])
      setHistory(nextHistory)
      setTransactions(nextTransactions)
    } catch {
      setError("Refund import succeeded, but its history could not be refreshed.")
    }
  }

  return (
    <section className="panel import-panel" id="refunds" aria-labelledby="refund-import-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="refund-import-title">Refunds and returns</h2>
            <span className="panel-badge">OWNER / ADMIN</span>
          </div>
          <p>Import merchandise refunds against completed order lines. Each refund remains traceable to its source batch.</p>
        </div>
      </div>

      <div className="import-controls">
        <label className="import-field">
          <span>Store</span>
          <select value={storeId} disabled={busy || stores.length === 0} onChange={(event) => {
            setStoreId(event.target.value)
            setPreview(null)
            setResult(null)
          }}>
            {stores.map((store) => <option key={store.id} value={store.id}>{store.name} · {store.currency}</option>)}
          </select>
        </label>
        <label className="import-field import-file-field">
          <span>Refund CSV</span>
          <input type="file" accept=".csv,text/csv" disabled={busy} onChange={(event) => {
            setFile(event.target.files?.item(0) ?? null)
            setPreview(null)
            setResult(null)
            setError(null)
          }} />
        </label>
        <button className="apply-button import-button" type="button" disabled={busy || !file || !storeId} onClick={() => void runPreview()}>
          {busy ? "Working…" : "Preview CSV"}
        </button>
      </div>

      <p className="import-schema-note">
        Required columns: refund_ref, order_ref, refunded_at, sku, quantity, restocked_quantity, refund_amount.
        Refunds reduce net sales on refunded_at; only restocked quantities reverse captured product cost.
        Inventory still comes from physical snapshots.
      </p>
      {file && <div className="import-file-name">Selected: {file.name}</div>}
      {error && <div className="error-banner import-message" role="alert">{error}</div>}
      {preview && <div className={`import-preview ${preview.valid ? "import-valid" : "import-invalid"}`}>
        <div className="import-preview-summary">
          <strong>{preview.already_imported ? "This exact file was already imported." : preview.valid ? "Refund CSV is ready to import." : `CSV has ${preview.error_count} validation error${preview.error_count === 1 ? "" : "s"}.`}</strong>
          <span>{preview.line_count} lines · {preview.refund_count} refunds</span>
        </div>
        {preview.errors.length > 0 && <ul className="import-errors" aria-label="CSV validation errors">
          {preview.errors.map((issue, index) => <li key={`${issue.row ?? "file"}-${issue.code}-${index}`}>{issue.row ? `Row ${issue.row}: ` : "File: "}{issue.message}</li>)}
          {preview.error_count > preview.errors.length && <li>Showing the first {preview.errors.length} errors.</li>}
        </ul>}
        {preview.valid && !preview.already_imported && !result && <button className="apply-button import-commit-button" type="button" disabled={busy} onClick={() => void commitImport()}>
          {busy ? "Importing…" : "Commit refund import"}
        </button>}
      </div>}
      {result && <div className="import-success" role="status">Imported {result.line_count} refund lines across {result.refund_count} refunds.</div>}

      <div className="import-history">
        <div className="import-history-heading"><strong>Recent refund imports</strong><span>{Math.min(history.length, 5)} shown</span></div>
        {history.length === 0 ? <p>No refund imports have been committed.</p> : <ul>
          {history.slice(0, 5).map((batch) => {
            const store = stores.find((candidate) => candidate.id === batch.store_id)
            return <li key={batch.import_batch_id}>
              <span><strong>{formatTimestamp(batch.created_at)}</strong><small>{store?.name ?? "Store"} · by {batch.user_subject} · {batch.source_sha256.slice(0, 12)}</small></span>
              <span>{batch.refund_count} refunds · {batch.line_count} lines</span>
            </li>
          })}
        </ul>}
      </div>

      <div className="import-history">
        <div className="import-history-heading"><strong>Recent refund lines</strong><span>{transactions.length} shown</span></div>
        {transactions.length === 0 ? <p>Refunded order lines will appear here after an import.</p> : <ul>
          {transactions.slice(0, 10).map((refund) => <li key={refund.refund_line_id}>
            <span><strong>{refund.refund_ref} · {refund.sku}</strong><small>Order {refund.order_ref} · {formatTimestamp(refund.refunded_at)} · {refund.quantity} returned, {refund.restocked_quantity} restocked · by {refund.imported_by} · batch {refund.import_batch_id.slice(0, 8)}</small></span>
            <span>{formatCurrency(refund.refund_amount, refund.currency)}</span>
          </li>)}
        </ul>}
      </div>
    </section>
  )
}
