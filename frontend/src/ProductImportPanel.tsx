import { useEffect, useState } from "react"
import {
  commitProductImport,
  getProductImportHistory,
  previewProductImport,
  type ApiCredentials,
  type ProductImportHistoryItem,
  type ProductImportPreview,
  type ProductImportResult,
} from "./api"

type ProductImportPanelProps = {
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

export function ProductImportPanel({ credentials, enabled, onImportCommitted }: ProductImportPanelProps) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ProductImportPreview | null>(null)
  const [result, setResult] = useState<ProductImportResult | null>(null)
  const [history, setHistory] = useState<ProductImportHistoryItem[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void getProductImportHistory(credentials, controller.signal).then((items) => {
      if (!controller.signal.aborted) setHistory(items)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load product import history.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [credentials, enabled])

  if (!enabled) return null

  async function runPreview() {
    if (!file || busy) return
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      setPreview(await previewProductImport(file, credentials))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not validate the product CSV.")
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
      const imported = await commitProductImport(file, credentials)
      setResult(imported)
      onImportCommitted()
      try {
        setHistory(await getProductImportHistory(credentials))
      } catch {
        setError("Product import succeeded, but recent import history could not be refreshed.")
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Product import could not be committed.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel import-panel" aria-labelledby="product-import-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="product-import-title">Product catalog</h2>
            <span className="panel-badge">OWNER</span>
          </div>
          <p>Load or update SKUs before importing their sales history.</p>
        </div>
      </div>

      <div className="import-controls product-import-controls">
        <label className="import-field import-file-field">
          <span>Catalog CSV</span>
          <input
            type="file"
            accept=".csv,text/csv"
            disabled={busy}
            onChange={(event) => {
              setFile(event.target.files?.item(0) ?? null)
              setPreview(null)
              setResult(null)
              setError(null)
            }}
          />
        </label>
        <button
          className="apply-button import-button"
          type="button"
          disabled={busy || !file}
          onClick={() => void runPreview()}
        >
          {busy ? "Working…" : "Preview catalog"}
        </button>
      </div>

      <p className="import-schema-note">
        Required columns: sku, name, category, unit_cost. Matching SKUs update current catalog
        details; past order cost snapshots are preserved.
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
                  ? "Catalog CSV is ready."
                  : `CSV has ${preview.error_count} validation error${preview.error_count === 1 ? "" : "s"}.`}
            </strong>
            <span>{preview.products_created} new · {preview.products_updated} updates</span>
          </div>
          {preview.errors.length > 0 && (
            <ul className="import-errors" aria-label="Product CSV validation errors">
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
              {busy ? "Importing…" : "Commit catalog"}
            </button>
          )}
        </div>
      )}

      {result && (
        <div className="import-success" role="status">
          Added {result.products_created} products and updated {result.products_updated}.
          {result.already_imported ? " This file was already imported." : ""}
        </div>
      )}

      <div className="import-history">
        <div className="import-history-heading">
          <strong>Recent catalog imports</strong>
          <span>{Math.min(history.length, 5)} shown</span>
        </div>
        {history.length === 0 ? (
          <p>No product catalog imports have been committed for this organization.</p>
        ) : (
          <ul>
            {history.slice(0, 5).map((batch) => (
              <li key={batch.import_batch_id}>
                <span><strong>{formatCreatedAt(batch.created_at)}</strong><small>{batch.input_rows} CSV rows</small></span>
                <span>{batch.products_created} new · {batch.products_updated} updated</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
