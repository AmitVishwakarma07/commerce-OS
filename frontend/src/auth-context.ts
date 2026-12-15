import { createContext } from "react"
import type { NewWorkspace, OrganizationMembership, RegistrationResult } from "./api"

export type AuthStatus = "loading" | "anonymous" | "authenticated" | "onboarding" | "error"

export type CommerceAuth = {
  status: AuthStatus
  mode: "development" | "oidc" | "account"
  accessToken: string | null
  displayName: string
  organizations: OrganizationMembership[]
  organizationId: string | null
  error: string | null
  notice: string | null
  signIn: () => Promise<void>
  signInWithPassword: (email: string, password: string, remember: boolean) => Promise<void>
  register: (input: {
    full_name: string
    email: string
    password: string
    password_confirmation: string
    accept_terms: boolean
  }) => Promise<RegistrationResult>
  createWorkspace: (workspace: NewWorkspace) => Promise<void>
  continueToDemo: () => Promise<void>
  signOut: () => Promise<void>
  selectOrganization: (organizationId: string) => void
  updateOrganization: (organization: OrganizationMembership) => void
}

export const AuthContext = createContext<CommerceAuth | null>(null)
