// Local pinned-Board server for the SSE differential: same board() options as
// the upstream local serve, plus an explicit short streamMaxMs for deadline
// checks. It accepts one test bearer token and serves /api/board.
import { pathToFileURL } from 'node:url'
import { createServer } from 'node:http'
import { mkdirSync } from 'node:fs'
import { join, resolve } from 'node:path'

const args = process.argv.slice(2)
function arg(name) { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined }
const port = Number(arg('--port'))
const dir = resolve(arg('--dir'))
const moduleDir = resolve(arg('--module-dir'))
const token = arg('--token') || 'test-token'
const streamMaxMs = Number(arg('--stream-max-ms') || '280000')
mkdirSync(dir, { recursive: true, mode: 0o700 })

const { board } = await import(pathToFileURL(join(moduleDir, 'index.node.mjs')).href)
const { local } = await import(pathToFileURL(join(moduleDir, 'backend-local.mjs')).href)

let handler = null
const server = createServer(async (req, res) => {
  if (!handler) { res.writeHead(503); res.end(); return }
  const origin = `http://127.0.0.1:${port}`
  const controller = new AbortController()
  res.on('close', () => controller.abort())
  try {
    let body
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      const chunks = []
      for await (const chunk of req) chunks.push(chunk)
      body = new Uint8Array(Buffer.concat(chunks))
    }
    const headers = new Headers()
    for (const [key, value] of Object.entries(req.headers)) {
      if (typeof value === 'string') headers.set(key, value)
      else if (Array.isArray(value)) for (const item of value) headers.append(key, item)
    }
    const response = await handler(new Request(`${origin}${req.url ?? '/'}`, {
      method: req.method ?? 'GET', headers, ...(body && body.length > 0 ? { body } : {}), signal: controller.signal,
    }))
    const out = {}
    response.headers.forEach((value, key) => { if (key !== 'set-cookie') out[key] = value })
    res.writeHead(response.status, out)
    if (response.body) {
      try {
        for await (const chunk of response.body) res.write(chunk)
      } catch {}
    }
    res.end()
  } catch (error) {
    if (!res.headersSent) {
      res.writeHead(500, { 'content-type': 'application/json' })
      res.end(JSON.stringify({ error: { code: 'internal', message: String(error?.message ?? error) } }))
    }
  }
})
await new Promise((done, fail) => { server.once('error', fail); server.listen(port, '127.0.0.1', done) })
const url = `http://127.0.0.1:${port}/api/board`
const backend = local({ dir })
const team = board({
  url,
  basePath: '/api/board',
  streamMaxMs,
  backend,
  authenticate: async (request) => {
    if (request.credential !== token) return null
    return { id: 'local:user:owner', kind: 'person', handle: 'owner' }
  },
})
try {
  await team.channels({ limit: 1 })
} catch (error) {
  console.error(String(error?.stack ?? error))
  process.exit(1)
}
handler = team.fetch
console.log('READY ' + url)
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, async () => {
    server.closeAllConnections()
    await new Promise((done) => server.close(done))
    await backend.close()
    process.exit(0)
  })
}
