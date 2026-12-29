import http from 'node:http'
import { spawn, execFileSync } from 'node:child_process'

const port = Number(process.env.PORT || '10000')
const apiPort = Number(process.env.FIELD_PLANNER_INTERNAL_API_PORT || '8761')
const legacyPort = Number(process.env.FIELD_PLANNER_INTERNAL_LEGACY_PORT || '8762')
const origin = new URL(process.env.FIELD_PLANNER_API_ORIGIN)
const local = ['localhost', '127.0.0.1', '[::1]'].includes(origin.hostname)
if (!Number.isInteger(port) || ![port, apiPort, legacyPort].every(value => value > 0 && value < 65536) ||
    new Set([port, apiPort, legacyPort]).size !== 3 || (!local && origin.protocol !== 'https:') ||
    origin.origin !== process.env.FIELD_PLANNER_API_ORIGIN || !process.env.DATABASE_URL ||
    (local && process.env.FIELD_PLANNER_DATABASE_INSTANCE_ID === 'field-planner-production')) {
  throw new Error('Configure an explicit deployment origin, PostgreSQL URL, and distinct service ports.')
}
const python = process.env.FIELD_PLANNER_PYTHON || 'python'
// Prepare the approved Forms schema before either application accepts traffic.
if (origin.origin === 'https://github-readyasm.onrender.com') {
  if (process.env.FIELD_PLANNER_DATABASE_INSTANCE_ID !== 'field-planner-production') {
    throw new Error('Expected the Field Planner production database identity.')
  }
  execFileSync(python, ['deploy/database.py', '--forms', '--apply'], {
    stdio: 'inherit', timeout: 120000,
  })
}
const children = new Set()
const sockets = new Set()
let stopping = false
const server = http.createServer(forward)
server.requestTimeout = 180_000
server.headersTimeout = 30_000
server.keepAliveTimeout = 5_000
server.on('connection', socket => {
  sockets.add(socket)
  socket.on('close', () => sockets.delete(socket))
})

function stop(code) {
  if (stopping) return
  stopping = true
  server.close()
  for (const socket of sockets) socket.destroy()
  for (const child of children) child.kill('SIGTERM')
  process.exitCode = code
  const timer = setTimeout(() => {
    for (const child of children) child.kill('SIGKILL')
    process.exit(code)
  }, 8000)
  timer.unref()
}

function start(name, args) {
  const child = spawn(python, args, {
    stdio: ['ignore', 'inherit', 'inherit'],
    env: { ...process.env, FIELD_PLANNER_API_DATABASE_URL: process.env.DATABASE_URL, FIELD_PLANNER_HYBRID: 'true' },
  })
  children.add(child)
  child.on('error', () => {
    console.error(name + ' could not start.')
    stop(1)
  })
  child.on('exit', (code, signal) => {
    children.delete(child)
    if (!stopping) {
      console.error(name + ' exited (' + (signal || code) + ').')
      stop(1)
    }
  })
}

function rawPath(request) {
  const path = request.url?.split('?')[0]
  if (!path?.startsWith('/') || path.startsWith('//') || /[\\]|%2f|%5c|%2e|(?:^|\/)\.{1,2}(?:\/|$)/i.test(path)) return null
  return path
}

function upstreamHeaders(request, upgrade = false) {
  const headers = { ...request.headers }
  const connectionHeaders = (headers.connection || '').split(',').map(value => value.trim().toLowerCase())
  for (const name of [...connectionHeaders, 'connection', 'keep-alive', 'proxy-authorization', 'proxy-connection',
    'te', 'trailer', 'transfer-encoding', 'upgrade', 'forwarded', 'x-forwarded-for', 'x-forwarded-host',
    'x-forwarded-proto', 'x-forwarded-port']) {
    delete headers[name]
  }
  headers.host = origin.host
  headers['x-forwarded-proto'] = origin.protocol.slice(0, -1)
  if (upgrade) {
    headers.connection = 'Upgrade'
    headers.upgrade = 'websocket'
  }
  return headers
}

function probe(target, path) {
  return new Promise(resolve => {
    const request = http.get({ hostname: '127.0.0.1', port: target, path, timeout: 2500 }, response => {
      response.resume()
      resolve(response.statusCode === 200)
    })
    request.on('timeout', () => request.destroy())
    request.on('error', () => resolve(false))
  })
}

async function forward(request, response) {
  const path = rawPath(request)
  if (!path) { response.writeHead(400).end(); return }
  if (path === '/healthz' && ['GET', 'HEAD'].includes(request.method)) {
    const health = await Promise.all([probe(apiPort, '/api/health'), probe(legacyPort, '/legacy/_stcore/health')])
    response.writeHead(health.every(Boolean) ? 200 : 503, { 'Cache-Control': 'no-store', 'Content-Type': 'text/plain' }).end(health.every(Boolean) ? 'ok' : 'unavailable')
    return
  }
  if (path === '/legacy') { response.writeHead(308, { Location: '/legacy/' }).end(); return }
  const legacy = path.startsWith('/legacy/')
  if (legacy && !['GET', 'HEAD', 'OPTIONS'].includes(request.method) && request.headers.origin !== origin.origin) {
    response.writeHead(403).end()
    return
  }
  const upstream = http.request({
    hostname: '127.0.0.1', port: legacy ? legacyPort : apiPort, path: request.url,
    method: request.method, headers: upstreamHeaders(request), timeout: 170_000,
  }, incoming => {
    const headers = { ...incoming.headers }
    delete headers.connection
    delete headers['keep-alive']
    delete headers['transfer-encoding']
    response.writeHead(incoming.statusCode, headers)
    incoming.on('error', () => response.destroy())
    incoming.pipe(response)
  })
  upstream.on('timeout', () => upstream.destroy())
  upstream.on('error', () => {
    if (response.headersSent) response.destroy()
    else response.writeHead(503, { 'Cache-Control': 'no-store' }).end('Field Planner is starting or unavailable.')
  })
  request.on('aborted', () => upstream.destroy())
  response.on('close', () => { if (!response.writableEnded) upstream.destroy() })
  request.pipe(upstream)
}

server.on('upgrade', (request, socket, head) => {
  if (rawPath(request) !== '/legacy/_stcore/stream' || request.headers.origin !== origin.origin ||
      request.headers.upgrade?.toLowerCase() !== 'websocket') {
    socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
    return
  }
  const upstream = http.request({
    hostname: '127.0.0.1', port: legacyPort, path: request.url,
    headers: upstreamHeaders(request, true), timeout: 10000,
  })
  upstream.on('upgrade', (response, target, buffered) => {
    target.setTimeout(0)
    const lines = ['HTTP/1.1 101 Switching Protocols']
    for (let index = 0; index < response.rawHeaders.length; index += 2) {
      lines.push(response.rawHeaders[index] + ': ' + response.rawHeaders[index + 1])
    }
    socket.write(lines.join('\r\n') + '\r\n\r\n')
    if (buffered.length) socket.write(buffered)
    if (head.length) target.write(head)
    target.on('error', () => socket.destroy())
    socket.on('error', () => target.destroy())
    target.on('close', () => socket.destroy())
    socket.on('close', () => target.destroy())
    socket.pipe(target).pipe(socket)
  })
  upstream.on('response', response => { response.resume(); socket.end('HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n') })
  upstream.on('timeout', () => upstream.destroy())
  upstream.on('error', () => socket.destroy())
  socket.on('error', () => upstream.destroy())
  socket.on('close', () => upstream.destroy())
  upstream.end()
})

const binding = local ? '127.0.0.1' : '0.0.0.0'
server.on('error', () => { console.error('Public HTTP listener could not start.'); stop(1) })
server.listen(port, binding, () => console.log('Field Planner gateway listening on port ' + port))
start('Python API', ['-m', 'uvicorn', 'src.react_api:production_app', '--factory', '--host', '127.0.0.1', '--port', String(apiPort), '--no-access-log', '--no-proxy-headers'])
start('Streamlit', ['-m', 'streamlit', 'run', 'app.py',
  '--server.address=127.0.0.1', '--server.port=' + legacyPort, '--server.baseUrlPath=legacy', '--server.headless=true',
  '--browser.serverAddress=' + origin.hostname, '--browser.serverPort=' + (origin.port || (origin.protocol === 'https:' ? '443' : '80')),
  '--server.fileWatcherType=none', '--client.showErrorDetails=none', '--client.toolbarMode=viewer',
  '--server.enableXsrfProtection=true', '--server.enableCORS=true', '--browser.gatherUsageStats=false'])
process.on('SIGTERM', () => stop(0))
process.on('SIGINT', () => stop(0))
