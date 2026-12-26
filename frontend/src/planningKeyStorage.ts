// Personal provider credentials are scoped to the signed-in account and tab.
// Like the existing login token, these values are accessible to scripts on this origin.
const KEY_PREFIX = 'jobinsight.deepseek-key.'

export function getPlanningKey(userId: string): string {
  if (!userId) return ''
  try {
    return window.sessionStorage.getItem(KEY_PREFIX + userId) ?? ''
  } catch {
    return ''
  }
}

export function savePlanningKey(userId: string, value: string): void {
  const key = value.trim()
  if (!userId || !key) throw new Error('A signed-in account and API key are required.')
  window.sessionStorage.setItem(KEY_PREFIX + userId, key)
}

export function removePlanningKey(userId: string): void {
  if (!userId) throw new Error('A signed-in account is required.')
  window.sessionStorage.removeItem(KEY_PREFIX + userId)
}
