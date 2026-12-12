import { useEffect, useState } from "react"
import {
  commitSalesImport,
  getImportStores,
  getSalesImportHistory,
  previewSalesImport,
  type ApiCredentials,
  type ImportStore,
  type SalesImportHistoryItem,
  type SalesImportPreview,
  type SalesImportResult,
} from "./api"

type SalesImportPanelProps = {
  credentials: ApiCredentials
  enabled: boolean
  onImportCommitted: () => void
}

function formatCreatedAt(value: string): string {
  const hasTimezone = value.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(value)
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(hasTimezone ? value : `${value}Z`))
}

export function SalesImportPanel({ credentials, enabled, onImportCommitted }: SalesImportPanelProps) {
  const [stores, setStores] = useState<ImportStore[]>([])
  const [storeId, setStoreId] = useState("")
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<SalesImportPreview | null>(null)
  const [result, setResult] = useState<SalesImportResult | null>(null)
  const [history, setHistory] = useState<SalesImportHistoryItem[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getImportStores(credentials, controller.signal),
      getSalesImportHistory(credentials, controller.signal),
    ]).then(([nextStores, nextHistory]) => {
      if (controller.signal.aborted) return
      setStores(nextStores)
      setStoreId((current) =>
        nextStores.some((store) => store.id === current) ? current : nextStores[0]?.id ?? "",
      )
      setHistory(nextHistory)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load sales import settings.")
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
      setPreview(await previewSalesImport(storeId, file, credentials))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not validate the CSV.")
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function commitImport() {
    if (!file || !storeId || !preview?.valid || preview.already_imported || busy) return
    setBusy(true)
    setError(null)
    try {
      const imported = await commitSalesImport(storeId, file, credentials)
      setResult(imported)
      onImportCommitted()
      try {
        setHistory(await getSalesImportHistory(credentials))
      } catch {
        setError("Sales import succeeded, but recent import history could not be refreshed.")
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sales import could not be committed.")
    } finally {
      setBusy(false)
    }
  }

  function selectFile(nextFile: File | null) {
    setFile(nextFile)
    setPreview(null)
    setResult(null)
    setError(null)
  }

  return (
    <section className="panel import-panel" aria-labelledby="sales-import-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="sales-import-title">Import sales</h2>
            <span className="panel-badge">OWNER</span>
          </div>
          <p>Preview a sales CSV before adding records to this organization.</p>
        </div>
      </div>

      <div className="import-controls">
        <label className="import-field">
          <span>Store</span>
          <select
            value={storeId}
            disabled={busy || stores.length === 0}
            onChange={(event) => {
              setStoreId(event.target.value)
              setPreview(null)
              setResult(null)
            }}
          >
            {stores.map((store) => (
              <option key={store.id} value={store.id}>
                {store.name} · {store.currency}
              </option>
            ))}
          </select>
        </label>
        <label className="import-field import-file-field">
          <span>CSV file</span>
          <input
            type="file"
            accept=".csv,text/csv"
            disabled={busy}
            onChange={(event) => selectFile(event.target.files?.item(0) ?? null)}
          />
        </label>
        <button
          className="apply-button import-button"
          type="button"
          disabled={busy || !file || !storeId}
          onClick={() => void runPreview()}
        >
          {busy ? "Working…" : "Preview CSV"}
        </button>
      </div>

      <p className="import-schema-note">
        Required columns: order_ref, placed_at, status, currency, sku, quantity, unit_price,
        discount, unit_cost_at_sale. Optional customer_ref links purchases to imported customers.
        Dates need a timezone, currency must match the store, and each SKU must already exist in the
        organization catalog.
      </p>

      {file && <div className="import-file-name">Selected: {file.name}</div>}
      {error && <div className="error-banner import-message" role="alert">{error}</div>}
      {preview && (
        <div className={`import-preview ${preview.valid ? "import-valid" : "import-invalid"}`}>
          <div className="import-preview-summary">
            <strong>
              {preview.already_imported
                ? "This exact file was already imported."
                : preview.valid
                  ? "CSV is ready to import."
                  : `CSV has ${preview.error_count} validation error${preview.error_count === 1 ? "" : "s"}.`}
            </strong>
            <span>{preview.input_rows} lines · {preview.order_count} orders</span>
          </div>
          {preview.errors.length > 0 && (
            <ul className="import-errors" aria-label="CSV validation errors">
              {preview.errors.map((issue, index) => (
                <li key={`${issue.row ?? "file"}-${issue.code}-${index}`}>
                  {issue.row ? `Row ${issue.row}: ` : "File: "}{issue.message}
                </li>
              ))}
              {preview.error_count > preview.errors.length && (
                <li>Showing the first {preview.errors.length} errors.</li>
              )}
            </ul>
          )}
          {preview.valid && !preview.already_imported && !result && (
            <button
              className="apply-button import-commit-button"
              type="button"
              disabled={busy}
              onClick={() => void commitImport()}
            >
              {busy ? "Importing…" : "Commit import"}
            </button>
          )}
        </div>
      )}

      {result && (
        <div className="import-success" role="status">
          Imported {result.input_rows} lines across {result.order_count} orders.
          {result.already_imported ? " This file was already imported." : ""}
        </div>
      )}

      <div className="import-history">
        <div className="import-history-heading">
          <strong>Recent imports</strong>
          <span>{Math.min(history.length, 5)} shown</span>
        </div>
        {history.length === 0 ? (
          <p>No sales imports have been committed for this organization.</p>
        ) : (
          <ul>
            {history.slice(0, 5).map((batch) => {
              const store = stores.find((candidate) => candidate.id === batch.store_id)
              return (
                <li key={batch.import_batch_id}>
                  <span><strong>{store?.name ?? "Store"}</strong><small>{formatCreatedAt(batch.created_at)}</small></span>
                  <span>{batch.order_count} orders · {batch.line_count} lines</span>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </section>
  )
}
