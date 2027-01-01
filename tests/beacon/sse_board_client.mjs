// Run the pinned Board client's events() against a Plasma origin with a
// browser-session Cookie injected by fetch. Logs each status/state transition
// so the black-box test can prove 503 retry (and 4xx would stop permanently).
import { appendFileSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { join, resolve } from 'node:path'

const args = process.argv.slice(2)
const arg = (name) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined }
const moduleDir = resolve(arg('--module-dir'))
const url = arg('--url')
const cookie = arg('--cookie')
const after = arg('--after')
const logPath = arg('--log')
writeFileSync(logPath, '')

const clientModule = await import(pathToFileURL(join(moduleDir, 'errors-JsF8NGQo.mjs')).href)
const createBoardClient = clientModule.createBoardClient ?? clientModule.p
if (typeof createBoardClient !== 'function') throw new Error('pinned Board client export not found')
const statuses = []
const states = []
const events = []
const log = (entry) => appendFileSync(logPath, JSON.stringify(entry) + '\n')
const controller = new AbortController()
const timeout = setTimeout(() => controller.abort(), 15000)
const fetchWithCookie = async (input, init = {}) => {
  const headers = new Headers(init.headers ?? {})
  headers.set('cookie', cookie)
  const response = await fetch(input, { ...init, headers })
  if (String(input).includes('/events')) {
    statuses.push(response.status)
    log({ status: response.status })
  }
  return response
}
const client = createBoardClient({ url, fetch: fetchWithCookie })
try {
  for await (const event of client.events({ after }, {
    signal: controller.signal,
    onState: (state) => {
      states.push(state)
      log({ state })
    },
  })) {
    events.push({ type: event.type, cursor: event.cursor, text: event.message?.text ?? null, id: event.message?.id ?? null })
    log({ event: events[events.length - 1] })
    controller.abort()
    break
  }
} catch (error) {
  if (!controller.signal.aborted) log({ error: String(error?.message ?? error), code: error?.code ?? null, status: error?.status ?? null })
}
clearTimeout(timeout)
process.stdout.write(JSON.stringify({ statuses, states, events }) + '\n')
