import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts"
import {
  createWorkspace as createWorkspaceRequest,
  getAccountSession,
  getMyOrganizations,
  loginAccount,
  logoutAccount,
  registerAccount,
  verifyEmail,
  type NewWorkspace,
  type OrganizationMembership,
  type RegistrationResult,
} from "./api"
import { AuthContext, type AuthStatus, type CommerceAuth } from "./auth-context"

type AuthMode = CommerceAuth["mode"]
type AuthInitialState = {
  status: AuthStatus
  mode: AuthMode
  accessToken: string | null
  displayName: string
  organizations: OrganizationMembership[]
  organizationId: string | null
  error: string | null
  notice: string | null
}

const organizationStorageKey = "commerceos.organization-id"
const authority = import.meta.env.VITE_OIDC_AUTHORITY?.trim() ?? ""
const clientId = import.meta.env.VITE_OIDC_CLIENT_ID?.trim() ?? ""
const oidcConfigured = Boolean(authority && clientId)

function createUserManager(): UserManager | null {
  if (!oidcConfigured) return null

  const resource = import.meta.env.VITE_OIDC_API_RESOURCE?.trim()
  return new UserManager({
    authority,
    client_id: clientId,
    redirect_uri: `${window.location.origin}/auth/callback`,
    silent_redirect_uri: `${window.location.origin}/auth/callback`,
    post_logout_redirect_uri: `${window.location.origin}/`,
    response_type: "code",
    scope: import.meta.env.VITE_OIDC_SCOPE?.trim() || "openid profile email",
    extraQueryParams: resource ? { resource } : undefined,
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: true,
    monitorSession: false,
  })
}

function chooseOrganization(organizations: OrganizationMembership[]): string | null {
  const stored = window.sessionStorage.getItem(organizationStorageKey)
  return organizations.find((organization) => organization.organization_id === stored)?.organization_id
    ?? organizations[0]?.organization_id
    ?? null
}

function displayName(user: User | null): string {
  if (!user) return "CommerceOS user"
  const name = user.profile.name ?? user.profile.email ?? user.profile.preferred_username
  return typeof name === "string" && name.trim() ? name : "CommerceOS user"
}

function withOrganizations(
  mode: AuthMode,
  userName: string,
  accessToken: string | null,
  organizations: OrganizationMembership[],
  notice: string | null = null,
): AuthInitialState {
  const organizationId = chooseOrganization(organizations)
  if (organizationId) window.sessionStorage.setItem(organizationStorageKey, organizationId)
  return {
    status: organizations.length ? "authenticated" : "onboarding",
    mode,
    accessToken,
    displayName: userName,
    organizations,
    organizationId,
    error: null,
    notice,
  }
}

async function initialize(manager: UserManager | null): Promise<AuthInitialState> {
  let notice: string | null = null
  if (window.location.pathname === "/verify-email") {
    const token = new URLSearchParams(window.location.search).get("token")
    if (token) {
      try {
        const result = await verifyEmail(token)
        notice = result.message
      } catch (cause) {
        notice = cause instanceof Error ? cause.message : "Could not verify that email link."
      }
    }
    window.history.replaceState({}, document.title, "/")
  }

  try {
    const accountSession = await getAccountSession()
    if (accountSession) {
      const organizations = await getMyOrganizations(null)
      return withOrganizations("account", accountSession.user.full_name, null, organizations, notice)
    }
  } catch (cause) {
    return {
      status: "error", mode: manager ? "oidc" : "account", accessToken: null,
      displayName: "", organizations: [], organizationId: null,
      error: cause instanceof Error ? cause.message : "Could not check your account session.", notice,
    }
  }

  try {
    let user: User | null = null
    if (manager) {
      if (window.location.pathname === "/auth/callback") {
        try {
          await manager.signinCallback()
        } finally {
          window.history.replaceState({}, document.title, "/")
        }
        if (window.parent !== window) {
          return {
            status: "anonymous", mode: "oidc", accessToken: null, displayName: "",
            organizations: [], organizationId: null, error: null, notice,
          }
        }
      }
      user = await manager.getUser()
      if (user && user.expired !== false) {
        await manager.removeUser()
        user = null
      }
      if (user?.access_token) {
        const organizations = await getMyOrganizations(user.access_token)
        return withOrganizations("oidc", displayName(user), user.access_token, organizations, notice)
      }
    }

    return {
      status: "anonymous",
      mode: manager ? "oidc" : "account",
      accessToken: null,
      displayName: "",
      organizations: [],
      organizationId: null,
      error: null,
      notice,
    }
  } catch (cause) {
    return {
      status: "error",
      mode: manager ? "oidc" : "account",
      accessToken: null,
      displayName: "",
      organizations: [],
      organizationId: null,
      error: cause instanceof Error ? cause.message : "Could not initialize CommerceOS identity.",
      notice,
    }
  }
}

const initialState: AuthInitialState = {
  status: "loading", mode: "account", accessToken: null, displayName: "",
  organizations: [], organizationId: null, error: null, notice: null,
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const manager = useMemo(createUserManager, [])
  const initialization = useRef<Promise<AuthInitialState> | null>(null)
  const [state, setState] = useState<AuthInitialState>(initialState)

  const refreshIdentity = useCallback(async (notice: string | null = null) => {
    const accountSession = await getAccountSession()
    if (accountSession) {
      const organizations = await getMyOrganizations(null)
      setState(withOrganizations("account", accountSession.user.full_name, null, organizations, notice))
      return
    }
    if (manager) {
      const user = await manager.getUser()
      if (user?.access_token && user.expired === false) {
        const organizations = await getMyOrganizations(user.access_token)
        setState(withOrganizations("oidc", displayName(user), user.access_token, organizations, notice))
        return
      }
    }
    setState({ ...initialState, status: "anonymous", mode: manager ? "oidc" : "account", notice })
  }, [manager])

  useEffect(() => {
    initialization.current ??= initialize(manager)
    let active = true
    void initialization.current.then((initial) => {
      if (active) setState(initial)
    })
    return () => { active = false }
  }, [manager])

  useEffect(() => {
    if (!manager) return
    const removeUserLoaded = manager.events.addUserLoaded((user) => {
      if (!user.access_token || user.expired !== false) return
      void getMyOrganizations(user.access_token).then((organizations) => {
        setState(withOrganizations("oidc", displayName(user), user.access_token, organizations))
      }).catch(() => setState((current) => ({ ...current, status: "error", error: "Could not load your organization access." })))
    })
    const removeUserUnloaded = manager.events.addUserUnloaded(() => {
      setState((current) => ({ ...current, status: "anonymous", accessToken: null }))
    })
    const removeTokenExpired = manager.events.addAccessTokenExpired(() => {
      setState((current) => ({ ...current, status: "anonymous", accessToken: null }))
    })
    return () => { removeUserLoaded(); removeUserUnloaded(); removeTokenExpired() }
  }, [manager])

  const signIn = useCallback(async () => {
    if (!manager) return
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      await manager.signinRedirect()
    } catch (cause) {
      setState((current) => ({ ...current, status: "anonymous", error: cause instanceof Error ? cause.message : "Could not start sign-in." }))
    }
  }, [manager])

  const signInWithPassword = useCallback(async (email: string, password: string, remember: boolean) => {
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      await loginAccount(email, password, remember)
      await refreshIdentity()
    } catch (cause) {
      setState((current) => ({ ...current, status: "anonymous", error: cause instanceof Error ? cause.message : "Could not sign in." }))
      throw cause
    }
  }, [refreshIdentity])

  const register = useCallback(async (input: {
    full_name: string; email: string; password: string; password_confirmation: string; accept_terms: boolean
  }): Promise<RegistrationResult> => {
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      const result = await registerAccount(input)
      if (result.verification_required) {
        setState({ ...initialState, status: "anonymous", mode: "account", notice: "Check your email for a verification link." })
      } else {
        await refreshIdentity()
      }
      return result
    } catch (cause) {
      setState((current) => ({ ...current, status: "anonymous", error: cause instanceof Error ? cause.message : "Could not create your account." }))
      throw cause
    }
  }, [refreshIdentity])

  const createWorkspace = useCallback(async (workspace: NewWorkspace) => {
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      await createWorkspaceRequest(workspace)
      await refreshIdentity("Your workspace is ready.")
    } catch (cause) {
      setState((current) => ({ ...current, status: "onboarding", error: cause instanceof Error ? cause.message : "Could not create the workspace." }))
      throw cause
    }
  }, [refreshIdentity])

  const continueToDemo = useCallback(async () => {
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      const organizations = await getMyOrganizations(null)
      if (!organizations.length) throw new Error("Demo data is not seeded yet. Run the seed command, then try again.")
      setState(withOrganizations("development", "Local demo", null, organizations))
    } catch (cause) {
      setState((current) => ({ ...current, status: "anonymous", error: cause instanceof Error ? cause.message : "Could not open the local demo." }))
    }
  }, [])

  const signOut = useCallback(async () => {
    if (state.mode === "account") {
      try { await logoutAccount() } finally {
        setState({ ...initialState, status: "anonymous", mode: "account" })
      }
      return
    }
    if (state.mode === "development") {
      setState({ ...initialState, status: "anonymous", mode: "account" })
      return
    }
    if (!manager) return
    try {
      await manager.signoutRedirect()
    } catch {
      await manager.removeUser()
      setState({ ...initialState, status: "anonymous", mode: "oidc" })
    }
  }, [manager, state.mode])

  const selectOrganization = useCallback((organizationId: string) => {
    if (!state.organizations.some((organization) => organization.organization_id === organizationId)) return
    window.sessionStorage.setItem(organizationStorageKey, organizationId)
    setState((current) => ({ ...current, organizationId }))
  }, [state.organizations])

  const updateOrganization = useCallback((organization: OrganizationMembership) => {
    setState((current) => ({
      ...current,
      organizations: current.organizations.map((item) =>
        item.organization_id === organization.organization_id ? organization : item,
      ),
    }))
  }, [])

  const value = useMemo<CommerceAuth>(() => ({
    ...state,
    signIn,
    signInWithPassword,
    register,
    createWorkspace,
    continueToDemo,
    signOut,
    selectOrganization,
    updateOrganization,
  }), [state, signIn, signInWithPassword, register, createWorkspace, continueToDemo, signOut, selectOrganization, updateOrganization])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
