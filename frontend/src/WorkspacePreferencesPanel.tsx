import { useState, type FormEvent } from "react"
import { updateWorkspacePreferences, type ApiCredentials, type OrganizationMembership } from "./api"
import "./WorkspacePreferencesPanel.css"

const commonTimezones = [
  "UTC",
  "America/Los_Angeles",
  "America/Denver",
  "America/Chicago",
  "America/New_York",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "Africa/Johannesburg",
  "Asia/Dubai",
  "Asia/Kolkata",
  "Asia/Singapore",
  "Asia/Shanghai",
  "Asia/Tokyo",
  "Australia/Sydney",
  "Pacific/Auckland",
]

export function WorkspacePreferencesPanel({
  organization,
  credentials,
  onSaved,
}: {
  organization: OrganizationMembership
  credentials: ApiCredentials
  onSaved: (organization: OrganizationMembership) => void
}) {
  const [name, setName] = useState(organization.name)
  const [timezone, setTimezone] = useState(organization.reporting_timezone ?? "UTC")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await updateWorkspacePreferences(
        { name: name.trim(), reporting_timezone: timezone.trim() },
        credentials,
      )
      setName(updated.name)
      setTimezone(updated.reporting_timezone ?? "UTC")
      onSaved(updated)
      setNotice("Workspace settings saved.")
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save workspace settings.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel workspace-preferences" id="workspace-settings" aria-labelledby="workspace-settings-title">
      <div className="panel-heading">
        <div>
          <div className="panel-title-row"><h2 id="workspace-settings-title">Workspace settings</h2></div>
          <p>Update the name and reporting time zone for this workspace.</p>
        </div>
        <span className="panel-badge">OWNER</span>
      </div>
      {error && <div className="preferences-error" role="alert">{error}</div>}
      {notice && <div className="preferences-notice" role="status">{notice}</div>}
      <form className="preferences-form" onSubmit={(event) => void save(event)}>
        <label>Workspace name
          <input required minLength={2} maxLength={160} value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <label>Reporting time zone
          <input
            required
            maxLength={80}
            list="workspace-timezone-options"
            value={timezone}
            onChange={(event) => setTimezone(event.target.value)}
            placeholder="Asia/Kolkata"
          />
          <datalist id="workspace-timezone-options">
            {commonTimezones.map((value) => <option key={value} value={value} />)}
          </datalist>
        </label>
        <p className="preferences-help">The reporting time zone determines which calendar date each transaction belongs to. Stored transaction timestamps are unchanged.</p>
        <button type="submit" className="apply-button" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button>
      </form>
    </section>
  )
}
