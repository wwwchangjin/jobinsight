// Standalone worker. All files come from this origin, no remote API requests.
let engine, dispatch, key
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
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const sealed = await crypto.subtle.encrypt({name:'AES-GCM', iv}, key, engine.FS.readFile(stateFile))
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
  const archive = file('application.zip')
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
from bridge import dispatch
  `)
  dispatch = engine.globals.get('dispatch')
  return {cached: to64(raw)}
}
async function handle({id, init, meta, data}) {
  try {
    if (init) return postMessage({id, ...await boot(init)})
    const result = JSON.parse(await dispatch(JSON.stringify(meta), data))
    if (meta.method !== 'GET' && result.status < 400) result.state = await save()
    postMessage({id, ...result})
  } catch (e) {
    console.error(e)
    postMessage({id, error:true})
  }
}
let queue = Promise.resolve()
onmessage = ({data}) => { queue = queue.then(() => handle(data)) }
