import { useCallback, useEffect, useState, type FormEvent } from "react"
import {
  createWorkspaceInvitation,
  getWorkspaceInvitations,
  getWorkspaceMembers,
  removeWorkspaceMember,
  revokeWorkspaceInvitation,
  updateWorkspaceMemberRole,
  type ApiCredentials,
  type CreatedWorkspaceInvitation,
  type WorkspaceInvitation,
  type WorkspaceMember,
} from "./api"
import "./TeamPanel.css"

function displayName(member: WorkspaceMember): string {
  return member.full_name || member.email || "External identity provider member"
}

function TeamTable({
  members,
  currentRole,
  credentials,
  onChanged,
}: {
  members: WorkspaceMember[]
  currentRole: "owner" | "admin"
  credentials: ApiCredentials
  onChanged: () => Promise<void>
}) {
  const [working, setWorking] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function changeRole(member: WorkspaceMember, role: WorkspaceMember["role"]) {
    setWorking(member.user_subject)
    setError(null)
    try {
      await updateWorkspaceMemberRole(member.user_subject, role, credentials)
      await onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update this member.")
    } finally {
      setWorking(null)
    }
  }

  async function remove(member: WorkspaceMember) {
    if (!window.confirm(`Remove ${displayName(member)} from this workspace?`)) return
    setWorking(member.user_subject)
    setError(null)
    try {
      await removeWorkspaceMember(member.user_subject, credentials)
      await onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not remove this member.")
    } finally {
      setWorking(null)
    }
  }

  return (
    <>
      {error && <div className="team-error" role="alert">{error}</div>}
      <div className="team-table-wrap">
        <table className="team-table">
          <thead><tr><th scope="col">Member</th><th scope="col">Role</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {members.map((member) => {
              const manageable = !member.is_current && member.role !== "owner"
                && (currentRole === "owner" || member.role === "analyst" || member.role === "viewer")
              return (
                <tr key={member.user_subject}>
                  <td><strong>{displayName(member)}{member.is_current ? " (you)" : ""}</strong><small>{member.email ?? member.user_subject}</small></td>
                  <td>{manageable ? (
                    <select aria-label={`Role for ${displayName(member)}`} value={member.role} disabled={working === member.user_subject} onChange={(event) => void changeRole(member, event.target.value as WorkspaceMember["role"])}>
                      {currentRole === "owner" && <option value="admin">Admin</option>}
                      <option value="analyst">Analyst</option>
                      <option value="viewer">Viewer</option>
                    </select>
                  ) : <span className={`team-role team-role-${member.role}`}>{member.role}</span>}</td>
                  <td className="team-actions">{manageable && <button type="button" className="team-remove" disabled={working === member.user_subject} onClick={() => void remove(member)}>Remove</button>}</td>
                </tr>
              )
            })}
            {members.length === 0 && <tr><td colSpan={3} className="team-empty">No workspace members found.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  )
}

function InvitationTable({
  invitations,
  credentials,
  onChanged,
}: {
  invitations: WorkspaceInvitation[]
  credentials: ApiCredentials
  onChanged: () => Promise<void>
}) {
  const [working, setWorking] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  async function revoke(invitation: WorkspaceInvitation) {
    setWorking(invitation.id)
    setError(null)
    try {
      await revokeWorkspaceInvitation(invitation.id, credentials)
      await onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not revoke this invitation.")
    } finally {
      setWorking(null)
    }
  }

  if (!invitations.length) return <p className="team-empty-copy">No pending invitations.</p>
  return (
    <>
      {error && <div className="team-error" role="alert">{error}</div>}
      <div className="team-invites">
        {invitations.map((invitation) => (
          <div className="team-invite-row" key={invitation.id}>
            <span><strong>{invitation.email}</strong><small>{invitation.role} · expires {new Date(invitation.expires_at).toLocaleDateString()}</small></span>
            <button type="button" className="team-remove" disabled={working === invitation.id} onClick={() => void revoke(invitation)}>Revoke</button>
          </div>
        ))}
      </div>
    </>
  )
}

export function TeamPanel({
  credentials,
  currentRole,
}: {
  credentials: ApiCredentials
  currentRole: "owner" | "admin"
}) {
  const [members, setMembers] = useState<WorkspaceMember[]>([])
  const [invitations, setInvitations] = useState<WorkspaceInvitation[]>([])
  const [email, setEmail] = useState("")
  const [role, setRole] = useState<WorkspaceInvitation["role"]>("analyst")
  const [created, setCreated] = useState<CreatedWorkspaceInvitation | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const reload = useCallback(async () => {
    const [memberRows, invitationRows] = await Promise.all([
      getWorkspaceMembers(credentials),
      getWorkspaceInvitations(credentials),
    ])
    setMembers(memberRows)
    setInvitations(invitationRows)
  }, [credentials])

  useEffect(() => {
    let active = true
    void Promise.all([getWorkspaceMembers(credentials), getWorkspaceInvitations(credentials)])
      .then(([memberRows, invitationRows]) => {
        if (!active) return
        setMembers(memberRows)
        setInvitations(invitationRows)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load workspace members.")
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [credentials])

  async function submitInvitation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setNotice(null)
    setCreated(null)
    try {
      const result = await createWorkspaceInvitation(email.trim(), role, credentials)
      setCreated(result)
      setNotice(result.message)
      setEmail("")
      await reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create the invitation.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel team-panel" id="team" aria-labelledby="team-title">
      <div className="panel-heading">
        <div><div className="panel-title-row"><h2 id="team-title">Workspace team</h2></div><p>Invite people and manage their access to this workspace.</p></div>
        <span className="panel-badge">{members.length} MEMBERS</span>
      </div>
      {error && <div className="team-error" role="alert">{error}</div>}
      {notice && <div className="team-notice" role="status">{notice}</div>}
      <div className="team-layout">
        <div>
          <h3 className="team-subtitle">Members</h3>
          {loading ? <p className="team-empty-copy">Loading workspace members…</p> : <TeamTable members={members} currentRole={currentRole} credentials={credentials} onChanged={reload} />}
        </div>
        <div className="team-side">
          <form className="team-invite-form" onSubmit={(event) => void submitInvitation(event)}>
            <h3 className="team-subtitle">Invite someone</h3>
            <label>Email address<input type="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="teammate@example.com" /></label>
            <label>Workspace role<select value={role} onChange={(event) => setRole(event.target.value as WorkspaceInvitation["role"])}>
              {currentRole === "owner" && <option value="admin">Admin</option>}
              <option value="analyst">Analyst</option>
              <option value="viewer">Viewer</option>
            </select></label>
            <button type="submit" className="apply-button" disabled={busy}>{busy ? "Sending…" : "Send invitation"}</button>
            {created?.development_invitation_url && <a className="team-dev-link" href={created.development_invitation_url}>Open local invitation link</a>}
          </form>
          <div className="team-pending">
            <h3 className="team-subtitle">Pending invitations</h3>
            <InvitationTable invitations={invitations} credentials={credentials} onChanged={reload} />
          </div>
        </div>
      </div>
      <p className="team-policy">Owners manage every role. Admins manage analysts and viewers. Invitations expire after seven days and can be revoked at any time.</p>
    </section>
  )
}
