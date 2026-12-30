import assert from 'node:assert/strict'
import test from 'node:test'
import { loadConfigFromFile } from 'vite'

test('dev proxy selects JobInsight and blocks payloads if its port changes owner', async (t) => {
  const previous = process.env.JOBINSIGHT_API_PORT
  t.after(() => {
    if (previous === undefined) delete process.env.JOBINSIGHT_API_PORT
    else process.env.JOBINSIGHT_API_PORT = previous
  })
  process.env.JOBINSIGHT_API_PORT = ''
  const checks = []
  let online = true
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    checks.push(url)
    assert.equal(options.redirect, 'error')
    assert.equal(options.headers, undefined)
    assert.equal(options.body, undefined)
    if (online && url === 'http://127.0.0.1:8765/api/health') {
      return Response.json({status: 'ok', database: 'demo.db', dataset_type: 'synthetic_demo', sources: []})
    }
    return Response.json({ status: 'ok' })
  })
  const load = async () => {
    const { config } = await loadConfigFromFile({ command: 'serve', mode: 'test' }, './vite.config.ts')
    return Object.values(config.server.proxy)[0]
  }
  const proxy = await load()
  assert.equal(proxy.target, 'http://127.0.0.1:8765')
  assert.deepEqual(checks, ['http://127.0.0.1:8000/api/health', 'http://127.0.0.1:8765/api/health'])
  const req = { url: '/api/resume/parse/txt', method: 'POST' }
  const res = { writeHead(code) { this.code = code }, end(data) { this.data = JSON.parse(data) } }
  assert.equal(await proxy.bypass(req, res), undefined)
  online = false
  assert.equal(await proxy.bypass(req, res), req.url)
  assert.equal(res.code, 503)
  assert.equal(res.data.error, 'api_unavailable')
  assert.equal(checks.length, 4)
  process.env.JOBINSIGHT_API_PORT = '18000'
  assert.equal((await load()).target, 'http://127.0.0.1:18000')
})
