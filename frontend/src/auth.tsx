import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts"
import { getMyOrganizations, type OrganizationMembership } from "./api"
import { AuthContext, type AuthStatus, type CommerceAuth } from "./auth-context"

type AuthInitialState = {
  status: AuthStatus
  accessToken: string | null
  displayName: string
  organizations: OrganizationMembership[]
  organizationId: string | null
  error: string | null
}

const organizationStorageKey = "commerceos.organization-id"
const authority = import.meta.env.VITE_OIDC_AUTHORITY?.trim() ?? ""
const clientId = import.meta.env.VITE_OIDC_CLIENT_ID?.trim() ?? ""
const oidcConfigured = Boolean(authority && clientId)
const partialOidcConfig = Boolean(authority) !== Boolean(clientId)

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
  if (!user) return "Local development"
  const name = user.profile.name ?? user.profile.email ?? user.profile.preferred_username
  return typeof name === "string" && name.trim() ? name : "CommerceOS user"
}

async function initialize(manager: UserManager | null): Promise<AuthInitialState> {
  if (partialOidcConfig) {
    return {
      status: "error",
      accessToken: null,
      displayName: "",
      organizations: [],
      organizationId: null,
      error: "Set both VITE_OIDC_AUTHORITY and VITE_OIDC_CLIENT_ID to enable browser sign-in.",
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
            status: "anonymous",
            accessToken: null,
            displayName: "",
            organizations: [],
            organizationId: null,
            error: null,
          }
        }
      }
      user = await manager.getUser()
      if (user && user.expired !== false) {
        await manager.removeUser()
        user = null
      }
      if (!user?.access_token) {
        return {
          status: "anonymous",
          accessToken: null,
          displayName: "",
          organizations: [],
          organizationId: null,
          error: null,
        }
      }
    }

    const organizations = await getMyOrganizations(user?.access_token ?? null)
    if (organizations.length === 0) {
      return {
        status: "error",
        accessToken: user?.access_token ?? null,
        displayName: displayName(user),
        organizations,
        organizationId: null,
        error: "This account does not have access to a CommerceOS organization yet.",
      }
    }
    const organizationId = chooseOrganization(organizations)
    if (organizationId) window.sessionStorage.setItem(organizationStorageKey, organizationId)
    return {
      status: "authenticated",
      accessToken: user?.access_token ?? null,
      displayName: displayName(user),
      organizations,
      organizationId,
      error: null,
    }
  } catch (cause) {
    return {
      status: "error",
      accessToken: null,
      displayName: "",
      organizations: [],
      organizationId: null,
      error: cause instanceof Error ? cause.message : "Could not initialize CommerceOS identity.",
    }
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const manager = useMemo(createUserManager, [])
  const initialization = useRef<Promise<AuthInitialState> | null>(null)
  const [state, setState] = useState<AuthInitialState>({
    status: "loading",
    accessToken: null,
    displayName: "",
    organizations: [],
    organizationId: null,
    error: null,
  })

  useEffect(() => {
    initialization.current ??= initialize(manager)
    let active = true
    void initialization.current.then((initial) => {
      if (active) setState(initial)
    })
    return () => {
      active = false
    }
  }, [manager])

  useEffect(() => {
    if (!manager) return
    const removeUserLoaded = manager.events.addUserLoaded((user) => {
      if (!user.access_token || user.expired !== false) return
      setState((current) => ({
        ...current,
        status: "authenticated",
        accessToken: user.access_token,
        displayName: displayName(user),
        error: null,
      }))
    })
    const removeUserUnloaded = manager.events.addUserUnloaded(() => {
      setState((current) => ({ ...current, status: "anonymous", accessToken: null }))
    })
    const removeTokenExpired = manager.events.addAccessTokenExpired(() => {
      setState((current) => ({ ...current, status: "anonymous", accessToken: null }))
    })
    return () => {
      removeUserLoaded()
      removeUserUnloaded()
      removeTokenExpired()
    }
  }, [manager])

  const signIn = useCallback(async () => {
    if (!manager) return
    setState((current) => ({ ...current, status: "loading", error: null }))
    try {
      await manager.signinRedirect()
    } catch (cause) {
      setState((current) => ({
        ...current,
        status: "error",
        error: cause instanceof Error ? cause.message : "Could not start sign-in.",
      }))
    }
  }, [manager])

  const signOut = useCallback(async () => {
    if (!manager) return
    try {
      await manager.signoutRedirect()
    } catch {
      await manager.removeUser()
      setState((current) => ({ ...current, status: "anonymous", accessToken: null }))
    }
  }, [manager])

  const selectOrganization = useCallback((organizationId: string) => {
    if (!state.organizations.some((organization) => organization.organization_id === organizationId)) return
    window.sessionStorage.setItem(organizationStorageKey, organizationId)
    setState((current) => ({ ...current, organizationId }))
  }, [state.organizations])

  const value = useMemo<CommerceAuth>(() => ({
    ...state,
    mode: manager ? "oidc" : "development",
    signIn,
    signOut,
    selectOrganization,
  }), [manager, selectOrganization, signIn, signOut, state])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
