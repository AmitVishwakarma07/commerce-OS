import { useContext } from "react"
import { AuthContext } from "./auth-context"

export function useCommerceAuth() {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error("useCommerceAuth must be used within AuthProvider.")
  return auth
}
