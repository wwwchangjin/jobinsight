// The bearer token is kept in sessionStorage so a refresh does not log the user
// out. sessionStorage is readable by any script on this origin, so a real
// deployment should reconsider an HttpOnly cookie; this course build accepts
// that trade-off explicitly rather than hiding it.
const TOKEN_KEY = 'jobinsight.token'

export function getToken(): string | null {
  try { return window.sessionStorage.getItem(TOKEN_KEY) } catch { return null }
}

export function setToken(token: string): boolean {
  try {
    window.sessionStorage.setItem(TOKEN_KEY, token)
    return true
  } catch {
    return false
  }
}

export function clearToken(): void {
  try { window.sessionStorage.removeItem(TOKEN_KEY) } catch { /* Storage is blocked. */ }
}
