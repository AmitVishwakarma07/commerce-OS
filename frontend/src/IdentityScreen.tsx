import { useEffect, useState, type FormEvent } from "react"
import {
  getInvitationTokenFromLocation,
  getWorkspaceInvitationPreview,
  requestPasswordReset,
  resendVerification,
  resetPassword,
  type AccountMessage,
  type NewWorkspace,
} from "./api"
import { useCommerceAuth } from "./useCommerceAuth"
import "./IdentityScreen.css"

type FormMode = "sign-in" | "register" | "forgot" | "reset"

function PasswordField({
  label,
  value,
  onChange,
  autoComplete,
  minLength,
  hint,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  autoComplete: string
  minLength: number
  hint?: string
}) {
  const [visible, setVisible] = useState(false)
  return (
    <label>{label}<span className="password-field-control">
      <input
        autoComplete={autoComplete}
        type={visible ? "text" : "password"}
        required
        minLength={minLength}
        maxLength={128}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      <button type="button" aria-label={visible ? "Hide password" : "Show password"} aria-pressed={visible} onClick={() => setVisible((current) => !current)}>
        {visible ? "Hide" : "Show"}
      </button>
    </span>{hint && <small>{hint}</small>}</label>
  )
}

function slugify(value: string): string {
  return value.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")
}

export function IdentityScreen() {
  const auth = useCommerceAuth()
  const resetToken = new URLSearchParams(window.location.search).get("token") ?? ""
  const invitationToken = window.location.pathname === "/accept-invitation"
    ? getInvitationTokenFromLocation()
    : ""
  const initialMode: FormMode = window.location.pathname === "/reset-password" ? "reset" : "sign-in"
  const [mode, setMode] = useState<FormMode>(initialMode)
  const [fullName, setFullName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [confirmation, setConfirmation] = useState("")
  const [remember, setRemember] = useState(false)
  const [terms, setTerms] = useState(false)
  const [message, setMessage] = useState<AccountMessage | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [workspaceName, setWorkspaceName] = useState("")
  const [workspaceSlug, setWorkspaceSlug] = useState("")
  const [slugEdited, setSlugEdited] = useState(false)
  const [storeName, setStoreName] = useState("")
  const [storeEdited, setStoreEdited] = useState(false)
  const [timezone, setTimezone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC")
  const [currency, setCurrency] = useState("INR")
  const [businessType, setBusinessType] = useState<NewWorkspace["business_type"]>("retailer")
  const [industry, setIndustry] = useState("")
  const [countryCode, setCountryCode] = useState("")
  const [websiteUrl, setWebsiteUrl] = useState("")
  const [businessSize, setBusinessSize] = useState<NewWorkspace["business_size"]>("small")
  const [invitationText, setInvitationText] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    if (!invitationToken) return () => { active = false }
    void getWorkspaceInvitationPreview(invitationToken)
      .then((preview) => {
        if (!active) return
        setEmail((current) => current || preview.email)
        setInvitationText(`You are invited to ${preview.workspace_name} as a ${preview.role}. Use ${preview.email}, verify that account if needed, then return to this invitation link to accept.`)
      })
      .catch((cause: unknown) => {
        if (active) setInvitationText(cause instanceof Error ? cause.message : "This invitation could not be loaded.")
      })
    return () => { active = false }
  }, [invitationToken])

  const error = localError ?? auth.error

  async function submitAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLocalError(null)
    setMessage(null)
    setBusy(true)
    try {
      if (mode === "sign-in") {
        await auth.signInWithPassword(email, password, remember)
      } else if (mode === "register") {
        const result = await auth.register({
          full_name: fullName,
          email,
          password,
          password_confirmation: confirmation,
          accept_terms: terms,
        })
        if (result.verification_required) {
          setMessage({
            message: "Check your inbox for a link to verify your email before signing in.",
            development_reset_url: null,
            development_verification_url: result.development_verification_url,
          })
          setMode("sign-in")
        }
      } else if (mode === "forgot") {
        setMessage(await requestPasswordReset(email))
      } else {
        if (!resetToken) throw new Error("This password reset link is missing its token.")
        const result = await resetPassword(resetToken, password, confirmation)
        window.history.replaceState({}, document.title, "/")
        setMode("sign-in")
        setPassword("")
        setConfirmation("")
        setMessage(result)
      }
    } catch (cause) {
      setLocalError(cause instanceof Error ? cause.message : "The request could not be completed.")
    } finally {
      setBusy(false)
    }
  }

  async function sendVerificationAgain() {
    setLocalError(null)
    setMessage(null)
    setBusy(true)
    try {
      setMessage(await resendVerification(email))
    } catch (cause) {
      setLocalError(cause instanceof Error ? cause.message : "Could not request a verification link.")
    } finally {
      setBusy(false)
    }
  }

  async function submitWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLocalError(null)
    setBusy(true)
    try {
      await auth.createWorkspace({
        name: workspaceName.trim(),
        slug: workspaceSlug.trim(),
        store_name: storeName.trim(),
        timezone,
        currency,
        business_type: businessType,
        industry: industry.trim(),
        country_code: countryCode,
        website_url: websiteUrl || null,
        business_size: businessSize,
      })
    } catch (cause) {
      setLocalError(cause instanceof Error ? cause.message : "Could not create the workspace.")
    } finally {
      setBusy(false)
    }
  }

  if (auth.status === "loading") {
    return (
      <main className="identity-screen">
        <section className="identity-card">
          <span className="brand-mark identity-brand"><span /></span>
          <div className="eyebrow">COMMERCE INTELLIGENCE</div>
          <h1>Preparing your workspace</h1>
          <p>Checking your account and organization access.</p>
          <span className="identity-spinner" role="status" />
        </section>
      </main>
    )
  }

  if (auth.status === "onboarding") {
    return (
      <main className="identity-screen">
        <section className="identity-card onboarding-card" aria-labelledby="onboarding-title">
          <span className="brand-mark identity-brand"><span /></span>
          <div className="eyebrow">YOUR COMMERCEOS ACCOUNT</div>
          <h1 id="onboarding-title">Create your workspace</h1>
          <p>Tell us about your business and create its first store. You can connect or import real data after setup.</p>
          {error && <div className="identity-error" role="alert">{error}</div>}
          <form className="identity-form" onSubmit={(event) => void submitWorkspace(event)}>
            <label>Workspace name<input required minLength={2} maxLength={160} value={workspaceName} onChange={(event) => {
              const next = event.target.value
              setWorkspaceName(next)
              if (!slugEdited) setWorkspaceSlug(slugify(next))
              if (!storeEdited) setStoreName(next.trim() ? `${next.trim()} Store` : "")
            }} /></label>
            <label>Workspace URL slug<input required minLength={3} maxLength={80} pattern="[a-z0-9]+(-[a-z0-9]+)*" value={workspaceSlug} onChange={(event) => {
              setSlugEdited(true)
              setWorkspaceSlug(event.target.value.toLowerCase())
            }} /><small>Lowercase letters, numbers, and hyphens.</small></label>
            <label>First store<input required maxLength={160} value={storeName} onChange={(event) => {
              setStoreEdited(true)
              setStoreName(event.target.value)
            }} /></label>
            <div className="identity-form-pair">
              <label>Business type<select value={businessType} onChange={(event) => setBusinessType(event.target.value as NewWorkspace["business_type"])}>
                <option value="retailer">Retailer</option>
                <option value="brand">Direct-to-consumer brand</option>
                <option value="marketplace">Marketplace</option>
                <option value="wholesaler">Wholesaler</option>
                <option value="other">Other</option>
              </select></label>
              <label>Industry or category<input required minLength={2} maxLength={80} list="commerce-industries" value={industry} onChange={(event) => setIndustry(event.target.value)} placeholder="Apparel, food, electronics…" />
                <datalist id="commerce-industries"><option>Apparel</option><option>Beauty</option><option>Electronics</option><option>Food &amp; beverage</option><option>Home &amp; living</option><option>Health &amp; wellness</option></datalist>
              </label>
            </div>
            <div className="identity-form-pair">
              <label>Country code<input required minLength={2} maxLength={2} list="commerce-countries" value={countryCode} onChange={(event) => setCountryCode(event.target.value.toUpperCase())} placeholder="IN" />
                <small>Two-letter ISO code</small>
                <datalist id="commerce-countries"><option value="IN">India</option><option value="US">United States</option><option value="GB">United Kingdom</option><option value="CA">Canada</option><option value="AU">Australia</option><option value="DE">Germany</option><option value="FR">France</option><option value="SG">Singapore</option></datalist>
              </label>
              <label>Business size<select value={businessSize} onChange={(event) => setBusinessSize(event.target.value as NewWorkspace["business_size"])}>
                <option value="solo">Just me</option><option value="small">2–10</option><option value="medium">11–50</option><option value="large">51–250</option><option value="enterprise">More than 250</option>
              </select></label>
            </div>
            <label>Website <span className="identity-optional">Optional</span><input type="url" maxLength={255} value={websiteUrl} onChange={(event) => setWebsiteUrl(event.target.value)} placeholder="https://example.com" /></label>
            <div className="identity-form-pair">
              <label>Time zone<input required maxLength={80} value={timezone} onChange={(event) => setTimezone(event.target.value)} /></label>
              <label>Currency<select value={currency} onChange={(event) => setCurrency(event.target.value)}>
                <option value="INR">INR · Indian Rupee</option>
                <option value="USD">USD · US Dollar</option>
                <option value="EUR">EUR · Euro</option>
                <option value="GBP">GBP · British Pound</option>
                <option value="CAD">CAD · Canadian Dollar</option>
                <option value="AUD">AUD · Australian Dollar</option>
                <option value="JPY">JPY · Japanese Yen</option>
              </select></label>
            </div>
            <button className="apply-button identity-action" disabled={busy || workspaceSlug.length < 3} type="submit">
              {busy ? "Creating workspace…" : "Create workspace"}
            </button>
          </form>
          <button className="identity-text-button" type="button" onClick={() => void auth.signOut()}>Sign out</button>
        </section>
      </main>
    )
  }

  const title = mode === "register" ? "Create your account"
    : mode === "forgot" ? "Reset your password"
      : mode === "reset" ? "Choose a new password" : "Welcome to CommerceOS"

  return (
    <main className="identity-screen">
      <section className="identity-card" aria-labelledby="identity-title">
        <span className="brand-mark identity-brand"><span /></span>
        <div className="eyebrow">COMMERCE INTELLIGENCE</div>
        <h1 id="identity-title">{title}</h1>
        <p>{mode === "register"
          ? "Create a secure account, then set up your workspace."
          : mode === "forgot" ? "We’ll send reset instructions if an account matches that email."
            : mode === "reset" ? "Use at least 12 characters and include three character types."
              : "Sign in or create an account to manage your commerce workspace."}</p>

        {invitationText && <div className="identity-notice" role="status">{invitationText}</div>}

        {auth.notice && <div className="identity-notice" role="status">{auth.notice}</div>}
        {error && <div className="identity-error" role="alert">{error}</div>}
        {message && <div className="identity-notice" role="status">
          {message.message}
          {message.development_reset_url && <a href={message.development_reset_url}>Open password reset link</a>}
          {message.development_verification_url && <a href={message.development_verification_url}>Verify this email</a>}
        </div>}

        {mode === "sign-in" && (
          <div className="identity-tabs" role="group" aria-label="Account options">
            <button className="selected" type="button">Email and password</button>
            {import.meta.env.VITE_OIDC_AUTHORITY && import.meta.env.VITE_OIDC_CLIENT_ID
              && <button type="button" onClick={() => void auth.signIn()}>Identity provider</button>}
          </div>
        )}

        <form className="identity-form" onSubmit={(event) => void submitAccount(event)}>
          {mode === "register" && <label>Full name<input autoComplete="name" required maxLength={160} value={fullName} onChange={(event) => setFullName(event.target.value)} /></label>}
          {mode !== "reset" && <label>Email<input autoComplete="email" type="email" required maxLength={254} value={email} onChange={(event) => setEmail(event.target.value)} /></label>}
          {(mode === "sign-in" || mode === "register" || mode === "reset") && <PasswordField label="Password" autoComplete={mode === "sign-in" ? "current-password" : "new-password"} minLength={mode === "sign-in" ? 1 : 12} value={password} onChange={setPassword} hint={mode === "sign-in" ? undefined : "At least 12 characters and three character types."} />}
          {(mode === "register" || mode === "reset") && <PasswordField label="Confirm password" autoComplete="new-password" minLength={12} value={confirmation} onChange={setConfirmation} />}
          {mode === "sign-in" && <label className="identity-check"><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} /> Keep me signed in for 30 days</label>}
          {mode === "register" && <label className="identity-check"><input type="checkbox" checked={terms} onChange={(event) => setTerms(event.target.checked)} required /> I accept the terms of service and privacy policy</label>}
          <button className="apply-button identity-action" type="submit" disabled={busy || (mode === "reset" && !resetToken)}>
            {busy ? "Please wait…" : mode === "sign-in" ? "Sign in" : mode === "register" ? "Create account" : mode === "forgot" ? "Send reset instructions" : "Update password"}
          </button>
        </form>

        {mode === "sign-in" && <div className="identity-links">
          <button type="button" onClick={() => { setMode("forgot"); setLocalError(null); setMessage(null) }}>Forgot password?</button>
          <button type="button" onClick={() => { setMode("register"); setLocalError(null); setMessage(null) }}>Create an account</button>
        </div>}
        {mode === "sign-in" && (auth.notice?.toLowerCase().includes("verification") || auth.error)
          && <button className="identity-text-button" disabled={!email || busy} type="button" onClick={() => void sendVerificationAgain()}>Resend verification link</button>}
        {(mode === "forgot" || mode === "reset" || mode === "register") && <button className="identity-text-button" type="button" onClick={() => {
          setMode("sign-in")
          setLocalError(null)
          setMessage(null)
          if (mode === "reset") window.history.replaceState({}, document.title, "/")
        }}>Back to sign in</button>}
        {(import.meta.env.VITE_DEMO_MODE === "true" || (import.meta.env.DEV && !import.meta.env.VITE_OIDC_AUTHORITY)) && <button className="identity-demo-button" type="button" disabled={busy} onClick={() => void auth.continueToDemo()}>
          Open local demo workspace
        </button>}
      </section>
    </main>
  )
}
