import { remaining, currentKey } from './aiSession'
import axios, { AxiosError, type AxiosAdapter } from 'axios'

export const browserMode = import.meta.env.VITE_BROWSER_CLASSROOM === '1'
const key = 'jobinsight.pages.v1.'
export const cachedClass = () => sessionStorage.getItem(key + 'session')
let worker: Worker
let serial = 0
type Reply = {
  id: number
  status: number
  body: string
  headers: Record<string,string>
  error?: boolean
  cached?: string
  denied?: boolean
  state?: string
  remaining?: {keyMinute:number; keyDay:number}
}
const waiting = new Map<number, { resolve: (r: Reply) => void; reject: (e: Error) => void }>()

function call(payload: object) {
  return new Promise<Reply>((resolve, reject) => {
    const id = ++serial
    waiting.set(id, { resolve, reject })
    worker.postMessage({ id, ...payload })
  })
}

export async function unlockBrowser(code: string) {
  worker?.terminate()
  worker = new Worker(import.meta.env.BASE_URL + 'worker.js?v=ai2')
  worker.onerror = () => {
    for (const p of waiting.values()) p.reject(Error('Worker failed'))
    waiting.clear()
  }
  worker.onmessage = ({ data }: MessageEvent<Reply>) => {
    const request = waiting.get(data.id)
    waiting.delete(data.id)
    if (data.error) request?.reject(Error('Browser runtime error'))
    else request?.resolve(data)
  }
  const result = await call({ init: { code, cached: cachedClass(), state: sessionStorage.getItem(key + 'state') } })
  if (result.denied) {
    sessionStorage.removeItem(key + 'session')
    sessionStorage.removeItem(key + 'state')
    return false
  }
  if (!result.cached) throw Error('Worker not initialized')
  sessionStorage.setItem(key + 'session', result.cached)
  return true
}

export const browserAdapter: AxiosAdapter = async config => {
  const data = config.data instanceof Blob
    ? new Uint8Array(await config.data.arrayBuffer())
    : new TextEncoder().encode(config.data ?? '')
  const headers = Object.fromEntries(Object.entries(config.headers.toJSON())
    .filter(([, v]) => v != null).map(([k,v]) => [k.toLowerCase(), String(v)]))
  if (headers['x-deepseek-api-key']) headers['x-deepseek-api-key'] = currentKey()
  const meta = { method: config.method?.toUpperCase() || 'GET', url: axios.getUri(config), headers }
  const reply = await call({meta, data})
  if (reply.remaining && headers['x-deepseek-api-key'] === currentKey()) remaining.value = reply.remaining
  if (reply.state) sessionStorage.setItem(key + 'state', reply.state)
  const response = { data: reply.body, headers: reply.headers, status: reply.status, statusText: '', config }
  if (reply.status >= 400) throw new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, null, response)
  return response
}
