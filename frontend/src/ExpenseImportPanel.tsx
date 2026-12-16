import { useEffect, useState } from "react"
import {
  commitExpenseImport,
  getExpenseImportHistory,
  getExpenseTransactions,
  previewExpenseImport,
  type ApiCredentials,
  type ExpenseImportHistoryItem,
  type ExpenseImportPreview,
  type ExpenseImportResult,
  type ExpenseTransaction,
} from "./api"

type ExpenseImportPanelProps = {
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

export function ExpenseImportPanel({ credentials, enabled, onImportCommitted }: ExpenseImportPanelProps) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ExpenseImportPreview | null>(null)
  const [result, setResult] = useState<ExpenseImportResult | null>(null)
  const [history, setHistory] = useState<ExpenseImportHistoryItem[]>([])
  const [transactions, setTransactions] = useState<ExpenseTransaction[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getExpenseImportHistory(credentials, controller.signal),
      getExpenseTransactions(credentials, controller.signal),
    ]).then(([nextHistory, nextTransactions]) => {
      if (controller.signal.aborted) return
      setHistory(nextHistory)
      setTransactions(nextTransactions)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load expense records.")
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
      setPreview(await previewExpenseImport(file, credentials))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not validate the expense CSV.")
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function commitImport() {
    if (!file || !preview?.valid || preview.already_imported || busy) return
    setBusy(true)
    setError(null)
    let committed = false
    try {
      setResult(await commitExpenseImport(file, credentials))
      onImportCommitted()
      committed = true
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Expense import could not be committed.")
    }
    if (committed) {
      try {
        const [nextHistory, nextTransactions] = await Promise.all([
          getExpenseImportHistory(credentials),
          getExpenseTransactions(credentials),
        ])
        setHistory(nextHistory)
        setTransactions(nextTransactions)
      } catch {
        setError("Expense import succeeded, but its history could not be refreshed.")
      }
    }
    setBusy(false)
  }

  return (
    <section className="panel import-panel" id="expenses" aria-labelledby="expense-import-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="expense-import-title">Operating expenses</h2>
            <span className="panel-badge">OWNER / ADMIN</span>
          </div>
          <p>Record actual expenses with their incurred date, source category, and currency.</p>
        </div>
      </div>

      <label className="import-field import-file-field">
        <span>Expense CSV</span>
        <input type="file" accept=".csv,text/csv" disabled={busy} onChange={(event) => {
          setFile(event.target.files?.item(0) ?? null)
          setPreview(null)
          setResult(null)
          setError(null)
        }} />
      </label>
      <p className="import-schema-note">
        Required columns: expense_ref, incurred_at, currency, category, description, amount.
        Dates need a timezone. Currency totals stay separate, and each expense reduces operating profit on its incurred date.
      </p>
      {file && <div className="import-file-name">Selected: {file.name}</div>}
      {error && <div className="error-banner import-message" role="alert">{error}</div>}
      <button className="apply-button import-button" type="button" disabled={busy || !file} onClick={() => void runPreview()}>
        {busy ? "Working…" : "Preview CSV"}
      </button>
      {preview && <div className={`import-preview ${preview.valid ? "import-valid" : "import-invalid"}`}>
        <div className="import-preview-summary">
          <strong>{preview.already_imported ? "This exact file was already imported." : preview.valid ? "Expense CSV is ready to import." : `CSV has ${preview.error_count} validation error${preview.error_count === 1 ? "" : "s"}.`}</strong>
          <span>{preview.expense_count} expenses · {Object.entries(preview.total_by_currency).map(([currency, amount]) => formatCurrency(amount, currency)).join(" · ") || "No totals"}</span>
        </div>
        {preview.errors.length > 0 && <ul className="import-errors" aria-label="CSV validation errors">
          {preview.errors.map((issue, index) => <li key={`${issue.row ?? "file"}-${issue.code}-${index}`}>{issue.row ? `Row ${issue.row}: ` : "File: "}{issue.message}</li>)}
          {preview.error_count > preview.errors.length && <li>Showing the first {preview.errors.length} errors.</li>}
        </ul>}
        {preview.valid && !preview.already_imported && !result && <button className="apply-button import-commit-button" type="button" disabled={busy} onClick={() => void commitImport()}>
          {busy ? "Importing…" : "Commit expense import"}
        </button>}
      </div>}
      {result && <div className="import-success" role="status">Imported {result.expense_count} expenses.</div>}

      <div className="import-history">
        <div className="import-history-heading"><strong>Recent expense imports</strong><span>{Math.min(history.length, 5)} shown</span></div>
        {history.length === 0 ? <p>No expense imports have been committed.</p> : <ul>
          {history.slice(0, 5).map((batch) => <li key={batch.import_batch_id}>
            <span><strong>{formatTimestamp(batch.created_at)}</strong><small>By {batch.user_subject} · {batch.source_sha256.slice(0, 12)}</small></span>
            <span>{batch.expense_count} expenses</span>
          </li>)}
        </ul>}
      </div>
      <div className="import-history">
        <div className="import-history-heading"><strong>Recent expenses</strong><span>{transactions.length} shown</span></div>
        {transactions.length === 0 ? <p>Recorded expenses will appear here after an import.</p> : <ul>
          {transactions.slice(0, 10).map((expense) => <li key={expense.expense_id}>
            <span><strong>{expense.category} · {expense.expense_ref}</strong><small>{expense.description ?? "No description"} · {formatTimestamp(expense.incurred_at)} · by {expense.imported_by}</small></span>
            <span>{formatCurrency(expense.amount, expense.currency)}</span>
          </li>)}
        </ul>}
      </div>
      <p className="customer-definition">Operating profit is gross profit minus recorded expenses. Expense amounts follow source records; CommerceOS does not estimate missing costs, allocate costs to products, or convert currencies.</p>
    </section>
  )
}
