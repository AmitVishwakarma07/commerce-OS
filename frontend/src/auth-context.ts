import { createContext } from "react"
import type { OrganizationMembership } from "./api"

export type AuthStatus = "loading" | "anonymous" | "authenticated" | "error"

export type CommerceAuth = {
  status: AuthStatus
  mode: "development" | "oidc"
  accessToken: string | null
  displayName: string
  organizations: OrganizationMembership[]
  organizationId: string | null
  error: string | null
  signIn: () => Promise<void>
  signOut: () => Promise<void>
  selectOrganization: (organizationId: string) => void
}

export const AuthContext = createContext<CommerceAuth | null>(null)
