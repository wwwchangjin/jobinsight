import { ref } from 'vue'

let secret = ''
export const configured = ref(false)
export const keyDialog = ref(false)
export const remaining = ref<{keyMinute:number; keyDay:number} | null>(null)
export function configureAI(value = '') {
  secret = value
  configured.value = Boolean(value)
  remaining.value = null
}
export function currentKey() { return secret }
export function requireAI() {
  if (!secret) keyDialog.value = true
  return Boolean(secret)
}
