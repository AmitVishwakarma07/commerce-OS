import { useEffect, useState } from "react"
import {
  acceptWorkspaceInvitation,
  getInvitationTokenFromLocation,
  getWorkspaceInvitationPreview,
  type WorkspaceInvitationPreview,
} from "./api"
import { useCommerceAuth } from "./useCommerceAuth"
import "./IdentityScreen.css"

export function InvitationAcceptance() {
  const auth = useCommerceAuth()
  const token = getInvitationTokenFromLocation()
  const [preview, setPreview] = useState<WorkspaceInvitationPreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [accepted, setAccepted] = useState(false)

  useEffect(() => {
    let active = true
    if (!token) return () => { active = false }
    void getWorkspaceInvitationPreview(token)
      .then((result) => { if (active) setPreview(result) })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : "This invitation could not be loaded.")
      })
    return () => { active = false }
  }, [token])

  async function accept() {
    setBusy(true)
    setError(null)
    try {
      await acceptWorkspaceInvitation(token)
      setAccepted(true)
      window.location.replace("/")
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not accept this invitation.")
    } finally {
      setBusy(false)
    }
  }

  const accountCanAccept = auth.mode === "account"
    && (auth.status === "authenticated" || auth.status === "onboarding")
  const displayedError = error ?? (!token ? "This invitation link is missing its token." : null)

  return (
    <main className="identity-screen">
      <section className="identity-card" aria-labelledby="invitation-title">
        <span className="brand-mark identity-brand"><span /></span>
        <div className="eyebrow">COMMERCE INTELLIGENCE</div>
        <h1 id="invitation-title">Join a workspace</h1>
        {preview ? <p>You have been invited to <strong>{preview.workspace_name}</strong> as a <strong>{preview.role}</strong>. This invitation was sent to {preview.email}.</p> : <p>Checking the invitation details.</p>}
        {displayedError && <div className="identity-error" role="alert">{displayedError}</div>}
        {accepted && <div className="identity-notice" role="status">Invitation accepted. Opening your workspace…</div>}
        {preview && !accountCanAccept && <div className="identity-notice" role="status">Sign in or create a CommerceOS account using {preview.email}, verify that email, then reopen this invitation link to accept it.</div>}
        {preview && accountCanAccept && <button className="apply-button identity-action" type="button" disabled={busy || accepted} onClick={() => void accept()}>{busy ? "Accepting…" : "Accept invitation"}</button>}
        {auth.status === "authenticated" && <button className="identity-text-button" type="button" onClick={() => void auth.signOut()}>Sign out</button>}
        <a className="invitation-back-link" href="/">Back to CommerceOS</a>
      </section>
    </main>
  )
}
