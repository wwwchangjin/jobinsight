import { defineConfig, loadEnv, type ProxyOptions } from 'vite'
import vue from '@vitejs/plugin-vue'

// Probe without cookies, Authorization or request bodies. Port 8000 may belong to another project.
async function isJobInsight(origin: string) {
  try {
    const response = await fetch(origin + '/api/health', {
      redirect: 'error',
      signal: AbortSignal.timeout(2000),
    })
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return false
    const health = await response.json()
    return health?.status === 'ok' && typeof health.database === 'string' &&
      typeof health.dataset_type === 'string' && Array.isArray(health.sources)
  } catch {
    return false
  }
}

export default defineConfig(async ({ command, mode }) => {
  const plugins = [vue()]
  if (command === 'build') return { plugins }
  const port = loadEnv(mode, '.', 'JOBINSIGHT_API_PORT').JOBINSIGHT_API_PORT
  if (port && (!/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535)) {
    throw new Error('JOBINSIGHT_API_PORT 应为 1 到 65535 之间的本机端口号。')
  }
  let target = 'http://127.0.0.1:' + (port || '8000')
  const local = 'http://127.0.0.1:8765'
  if (!port && !(await isJobInsight(target)) && await isJobInsight(local)) target = local
  console.info('[JobInsight] /api -> ' + target + '/api')
  const api: ProxyOptions = {
    target,
    changeOrigin: true,
    async bypass(req, res) {
      // Pin one backend for the whole dev session, including after a backend restart.
      if (!res) return false
      if (await isJobInsight(target)) return
      res.writeHead(503, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
      res.end(JSON.stringify({ error: 'api_unavailable' }))
      return req.url || '/api'
    },
  }
  const proxy = { '^/api(?:/|$)': api }
  return { plugins, server: { port: 5173, proxy }, preview: { proxy } }
})
