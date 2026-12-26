import { reactive } from 'vue'
import { clearResume } from './resumeSession'
import { removePlanningKey } from './planningKeyStorage'
import { api } from './api'
import type { User } from './types'
import { clearToken, getToken } from './tokenStorage'

export const authState = reactive<{ user: User | null; ready: boolean }>({
  user: null,
  ready: false,
})

let loading: Promise<void> | null = null

async function load(): Promise<void> {
  if (!getToken()) {
    authState.ready = true
    return
  }
  try {
    authState.user = await api.me()
  } catch {
    // The 401 interceptor already clears an invalid token. A network failure
    // must not discard a token that may still be valid.
    authState.user = null
  } finally {
    authState.ready = true
  }
}

/** Loads the persisted session once; safe to call from the router guard. */
export function loadSession(): Promise<void> {
  if (authState.ready) return Promise.resolve()
  if (!loading) {
    loading = load().finally(() => {
      loading = null
    })
  }
  return loading
}

export function setSession(user: User): void {
  authState.user = user
  authState.ready = true
}

export function clearSession(): void {
  clearResume()
  if (authState.user) {
    try {
      removePlanningKey(authState.user.id)
    } catch {
      /* Storage may have been disabled. */
    }
  }
  authState.user = null
  clearToken()
}
