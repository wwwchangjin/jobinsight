// Standalone worker. All files come from this origin, no remote API requests.
let engine, dispatch, key, requestKey, remaining
// Synchronous calls are restricted to the dedicated Python worker, never the UI thread.
self.jobInsightAI = (task, json) => {
  if (!requestKey) return '{"error":"api_key"}'
  try {
    const xhr = new XMLHttpRequest()
    xhr.open('POST','https://jobinsight-ai-entry.pages.dev/v1/assist',false)
    xhr.setRequestHeader('Authorization','Bearer '+requestKey)
    xhr.setRequestHeader('Content-Type','application/json')
    xhr.send(JSON.stringify({task,context:JSON.parse(json)}))
    const result = JSON.parse(xhr.responseText)
    if(result.remaining) remaining=result.remaining
    if(result.error==='quota') result.error='quota_'+result.scope
    return JSON.stringify(result)
  } catch { return '{"error":"network"}' }
}
self.jobInsightFeed = agency => {
  try {
    const xhr = new XMLHttpRequest()
    const url=agency ? 'https://data.cityofnewyork.us/resource/kpav-sd4t.json?$select=job_id,business_title,agency,job_category,job_description,posting_date&$order=posting_date%20DESC,job_id%20DESC&posting_type=External&$limit=10&$offset=0&agency='+encodeURIComponent(agency) : 'https://data.cityofnewyork.us/resource/kpav-sd4t.json?$select=agency,count(*)%20as%20total&posting_type=External&$group=agency&$order=total%20DESC&$limit=16'
    xhr.open('GET',url,false)
    xhr.send()
    return xhr.status===200 ? xhr.responseText : '[]'
  } catch {return '[]'}
}
const base = new URL('./runtime/', self.location.href).href
const stateFile = '/app/classroom.career.db'
async function file(name) {
  const response = await fetch(base + name)
  if (!response.ok) throw Error('Missing runtime asset: ' + name)
  return new Uint8Array(await response.arrayBuffer())
}
const from64 = value => Uint8Array.from(atob(value), c => c.charCodeAt(0))
function to64(bytes) {
  let s = ''
  for (let i=0; i<bytes.length; i+=8192) s += String.fromCharCode(...bytes.subarray(i,i+8192))
  return btoa(s)
}
async function open(blob) {
  return new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM', iv:blob.slice(0,12)},key,blob.slice(12)))
}
async function save() {
  engine.runPython("snapshot_state()")
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const sealed = await crypto.subtle.encrypt({name:'AES-GCM', iv}, key, engine.FS.readFile('/app/session.db'))
  const bytes = new Uint8Array(12 + sealed.byteLength)
  bytes.set(iv)
  bytes.set(new Uint8Array(sealed),12)
  return to64(bytes)
}
async function boot({code, cached, state}) {
  const snapshot = await file('classroom.bin')
  let raw
  if (cached) raw = from64(cached)
  else {
    const material = await crypto.subtle.importKey('raw',new TextEncoder().encode(code),'PBKDF2',false,['deriveBits'])
    raw = new Uint8Array(await crypto.subtle.deriveBits({
      name:'PBKDF2',hash:'SHA-256',salt:snapshot.slice(0,16),iterations:600000,
    },material,256))
  }
  key = await crypto.subtle.importKey('raw',raw,'AES-GCM',false,['decrypt','encrypt'])
  let catalog
  try { catalog = await open(snapshot.slice(16)) }
  catch { return {denied:true} }
  importScripts(base+'pyodide.js')
  const archive = file('application.zip?v=ai2')
  engine = await loadPyodide({indexURL:base, packages:['sqlite3','hashlib','ssl','pydantic-core','markupsafe','lzma']})
  engine.FS.mkdirTree('/app')
  engine.FS.chdir('/app')
  engine.unpackArchive(await archive,'zip',{extractDir:'/app'})
  engine.FS.writeFile('/app/classroom.z',catalog)
  if (state) engine.FS.writeFile(stateFile,await open(from64(state)))
  await engine.runPythonAsync(`
import sys, zlib
from pathlib import Path
sys.path.insert(0, '/app')
Path('/app/classroom.db').write_bytes(zlib.decompress(Path('/app/classroom.z').read_bytes()))
from bridge import dispatch, snapshot_state
  `)
  dispatch = engine.globals.get('dispatch')
  return {cached: to64(raw)}
}
async function handle({id, init, meta, data}) {
  try {
    if (init) return postMessage({id, ...await boot(init)})
    requestKey = meta.headers['x-deepseek-api-key'] || ''
    remaining = null
    if(requestKey) meta.headers['x-deepseek-api-key']='browser'
    const result = JSON.parse(await dispatch(JSON.stringify(meta), data))
    result.remaining = remaining
    if (meta.method !== 'GET' && result.status < 400 &&
        /^\/api\/(auth|users|profile|assessments|career-plans|learning-tasks|career-records|insight\/reviews)(\/|$)/.test(meta.url)) {
      result.state = await save()
    }
    postMessage({id, ...result})
  } catch (e) {
    postMessage({id, error:true})
  } finally { requestKey = undefined }
}
let queue = Promise.resolve()
onmessage = ({data}) => { queue = queue.then(() => handle(data)) }
