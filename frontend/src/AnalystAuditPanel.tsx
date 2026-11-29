import { useEffect, useState } from "react"
import {
  getAgentRunAudits,
  getToolExecutionAudits,
  type AgentRunAudit,
  type ApiCredentials,
  type ToolExecutionAudit,
} from "./api"

type AnalystAuditPanelProps = {
  credentials: ApiCredentials
  enabled: boolean
  lastRunId: string | null
}

function formatDate(value: string): string {
  const hasTimezone = value.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(value)
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(hasTimezone ? value : `${value}Z`))
}

function RunRecord({ run }: { run: AgentRunAudit }) {
  return (
    <details className="audit-record">
      <summary>
        <span className="audit-record-main">
          <strong>{formatDate(run.created_at)}</strong>
          <small>{run.model} · {run.question_chars} question characters</small>
        </span>
        <span className={`audit-outcome outcome-${run.outcome}`}>{run.outcome}</span>
      </summary>
      <div className="audit-record-detail">
        <div><span>Run ID</span><code>{run.id}</code></div>
        <div><span>Duration</span><strong>{run.duration_ms} ms</strong></div>
        <div><span>Tools</span><strong>{run.tool_names.length ? run.tool_names.join(", ") : "None"}</strong></div>
        {run.error_code && <div><span>Error code</span><code>{run.error_code}</code></div>}
        {run.tool_audit_ids.length > 0 && (
          <div className="audit-id-list">
            <span>Tool audit IDs</span>
            {run.tool_audit_ids.map((auditId) => <code key={auditId}>{auditId}</code>)}
          </div>
        )}
      </div>
    </details>
  )
}

function ToolRecord({ audit }: { audit: ToolExecutionAudit }) {
  return (
    <details className="audit-record">
      <summary>
        <span className="audit-record-main">
          <strong>{audit.tool_name}</strong>
          <small>{formatDate(audit.created_at)} · {audit.duration_ms} ms</small>
        </span>
        <span className={`audit-outcome outcome-${audit.outcome}`}>{audit.outcome}</span>
      </summary>
      <div className="audit-record-detail">
        <div><span>Audit ID</span><code>{audit.id}</code></div>
        {audit.agent_run_id && <div><span>Agent run</span><code>{audit.agent_run_id}</code></div>}
        {audit.error_code && <div><span>Error code</span><code>{audit.error_code}</code></div>}
        <div className="audit-json">
          <span>Validated input</span>
          <pre>{JSON.stringify(audit.input_arguments, null, 2)}</pre>
        </div>
        <div className="audit-json">
          <span>Result summary</span>
          <pre>{audit.result_summary ? JSON.stringify(audit.result_summary, null, 2) : "No result summary"}</pre>
        </div>
      </div>
    </details>
  )
}

export function AnalystAuditPanel({ credentials, enabled, lastRunId }: AnalystAuditPanelProps) {
  const [runs, setRuns] = useState<AgentRunAudit[]>([])
  const [toolAudits, setToolAudits] = useState<ToolExecutionAudit[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getAgentRunAudits(credentials, controller.signal),
      getToolExecutionAudits(credentials, controller.signal),
    ]).then(([runResponse, toolResponse]) => {
      if (controller.signal.aborted) return
      setRuns(runResponse.items)
      setToolAudits(toolResponse.items)
      setError(null)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load analyst audit history.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [credentials, enabled, lastRunId, refreshKey])

  if (!enabled) return null

  return (
    <section className="panel audit-panel" id="audits" aria-labelledby="audit-title">
      <div className="panel-heading audit-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="audit-title">Analyst audit trail</h2>
            <span className="panel-badge">OWNER</span>
          </div>
          <p>Review each analyst run and the validated read-only tools it used.</p>
        </div>
        <button
          className="audit-refresh"
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            setError(null)
            setRefreshKey((value) => value + 1)
          }}
        >
          {busy ? "Loading…" : "Refresh"}
        </button>
      </div>

      <p className="audit-privacy-note">
        Prompts and answers are not retained. The audit stores run metadata, validated tool inputs,
        compact result summaries, and outcomes.
      </p>
      {error && <div className="error-banner import-message" role="alert">{error}</div>}

      <div className="audit-columns">
        <div className="audit-list">
          <div className="audit-list-heading"><strong>Analyst runs</strong><span>{runs.length} recent</span></div>
          {runs.length === 0 ? (
            <p className="audit-empty">No analyst runs recorded for this organization.</p>
          ) : runs.map((run) => <RunRecord key={run.id} run={run} />)}
        </div>
        <div className="audit-list">
          <div className="audit-list-heading"><strong>Tool calls</strong><span>{toolAudits.length} recent</span></div>
          {toolAudits.length === 0 ? (
            <p className="audit-empty">No tool calls recorded for this organization.</p>
          ) : toolAudits.map((audit) => <ToolRecord key={audit.id} audit={audit} />)}
        </div>
      </div>
      {!busy && !error && runs.length === 0 && toolAudits.length === 0 && (
        <p className="audit-empty">Ask the Commerce Analyst or use an analytics tool to create the first audit record.</p>
      )}
    </section>
  )
}
