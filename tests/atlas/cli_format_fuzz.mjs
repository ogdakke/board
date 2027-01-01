#!/usr/bin/env node
// Reproducible generator for CLI formatter fuzz fixtures.
// Run against the pinned Board checkout, not in CI:
//   node tests/atlas/cli_format_fuzz.mjs --pinned /path/to/vercel/board \
//     --node-modules /path/to/tests/parity/node_modules \
//     --seed 20270101 --count 300 --out tests/atlas/cli_format_fuzz.json
//
// It copies the pinned packages/board/src to a temp dir, links the repo's
// tests/parity/node_modules (for zod), imports the real pinned format.ts, and
// records per-message and whole-thread expected bytes.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(here, '../..')
function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`)
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback
}
const pinnedArg = arg('pinned', '/home/dw/.cache/beacon-upstream/board')
const seed = Number(arg('seed', '20270101'))
const count = Number(arg('count', '300'))
const outPath = path.resolve(repoRoot, arg('out', 'tests/atlas/cli_format_fuzz.json'))
const nodeModules = path.resolve(arg('node-modules', path.join(repoRoot, 'tests/parity/node_modules')))
const NOW = 1767225600000
Date.now = () => NOW

function pinnedSrc() {
  const candidates = [
    path.join(pinnedArg, 'packages/board/src'),
    path.join(pinnedArg, 'src'),
  ]
  for (const c of candidates) if (fs.existsSync(path.join(c, 'cli/format.ts'))) return c
  throw new Error(`pinned Board source with cli/format.ts not found under ${pinnedArg}`)
}
function loadPinned() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'plasma-format-pin-'))
  const src = path.join(tmp, 'src')
  fs.cpSync(pinnedSrc(), src, { recursive: true })
  if (!fs.existsSync(path.join(nodeModules, 'zod'))) throw new Error(`zod not found in --node-modules ${nodeModules}; run npm ci --prefix tests/parity`)
  fs.symlinkSync(nodeModules, path.join(tmp, 'node_modules'), 'dir')
  return { tmp, src }
}
const staged = loadPinned()
const fmt = await import(pathToFileURL(path.join(staged.src, 'cli/format.ts')).href)

const outBytes = (s) => Buffer.from(s, 'utf8').toString('utf8')
const iso = (ms) => new Date(NOW + ms).toISOString()
function mulberry32(a) {
  return function () {
    let t = (a += 0x6d2b79f5)
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const rnd = mulberry32(seed)
const pick = (a) => a[Math.floor(rnd() * a.length)]
const int = (n) => Math.floor(rnd() * n)
const chance = (p) => rnd() < p
const pad = (n) => 'x'.repeat(n)

const actors = [
  { id: 'vercel:user:u1', name: 'Ada Lovelace', handle: 'ada' },
  { id: 'vercel:user:u2', name: 'Bob Builder', handle: 'bob' },
  { id: 'vercel:user:u3', name: 'Käyttö Test', handle: 'kaytto' },
  { id: 'vercel:user:u4', name: 'Claude', handle: 'claude', via: { name: 'Ada', environment: 'production' } },
  { id: 'vercel:user:u5', name: 'Fixer', handle: 'fixer', via: { name: 'Bob', environment: 'preview' } },
  { id: 'github:user:35613825', name: 'Vercel', handle: 'vercel', kind: 'external', platform: 'github', verified: true },
]
const actorFor = (a) => ({
  name: a.name, handle: a.handle,
  ...(a.via ? { via: a.via } : {}),
  ...(a.kind ? { kind: a.kind } : {}),
  ...(a.platform ? { platform: a.platform } : {}),
  ...(a.verified ? { verified: true } : {}),
})
const actorId = (a) => a.id
const byFor = (a) => {
  const plus = a.id.indexOf('+')
  const principal = plus >= 0 ? a.id.slice(0, plus) : a.id
  const profile = plus >= 0 ? a.id.slice(plus + 1) : null
  return { actor: a.id, principal, profile }
}
const known = Object.fromEntries(actors.map((a) => [a.id, a.name]))
known['vercel:user:u9'] = 'Outside Helper'
const mentioned = { 'vercel:user:u9': 'outside' }
const emojis = ['🚀', '😀', '👩🏽‍💻', '✅', '❤️', 'e\u0301', 'käyttö', '🎉']
const labelValues = ['urgent', 'low', 'cli', 'e\u0301', 'a\tb', 'line1\nline2']
const attachments = (i) => Array.from({ length: int(3) + (chance(0.2) ? 1 : 0) }, (_, j) => ({
  name: pick(['report.pdf', 'käyttö.txt', 'shot.png', 'log file.log']),
  type: pick(['application/pdf', 'text/plain', 'image/png']),
  size: pick([0, 12, 512, 1024, 1536, 1_234_567, 1048576]),
  id: `att_${i}_${j}`,
}))
const taskStates = ['waiting', 'ready', 'claimed', 'blocked', 'completed', 'failed', 'canceled']
function taskFor(i, a, state) {
  const owner = actorId(a)
  const other = actorId(pick(actors))
  return {
    state,
    owner,
    needs: state === 'waiting' ? ['m1', 'm2'] : [],
    for: chance(0.35) ? (other.includes('+') ? other : `${other}+fixer`) : null,
    claim: state === 'claimed' ? { actor: other, until: iso((chance(0.3) ? -5 : 15) * 60000) } : null,
    blocked: state === 'blocked' ? { kind: pick(['needs_input', 'awaiting_approval', null]), reason: pick(['Need a decision from product  ', 'blocked on env\r\nsecond line', 'x'.repeat(80)]) } : null,
    result: state === 'completed' ? pick(['finished cleanly', 'first keeps spaces  \r\nsecond line', 'done ' + '😀'.repeat(20)]) : null,
    reason: (state === 'failed' || state === 'canceled') ? pick(['tests failed  \r\nmore', 'superseded by #12', '😀'.repeat(25)]) : null,
  }
}
function labelObj(i, taskState) {
  const o = {}
  if (chance(0.5)) o.b = pick(labelValues)
  if (chance(0.3)) o['2'] = pick(labelValues)
  if (chance(0.3)) o['1'] = pick(labelValues)
  if (taskState) o['board.task'] = taskState
  if (chance(0.3)) o.kind = pick(labelValues)
  return o
}
function reactionObj(i) {
  const o = {}
  const keys = ['100', 'eyes', '2', 'thumbs_up', '+1', '1']
  for (const k of keys) if (chance(0.18)) o[k] = [actorId(pick(actors)), actorId(pick(actors))]
  return o
}
const linkFor = (i) => {
  const kind = pick(['snapshot', 'snapshot', 'removed', 'unavailable'])
  const files = []
  if (chance(0.5)) files.push({ name: 'clip.png', url: 'https://files.example/clip.png', attachment: null })
  if (chance(0.5)) files.push({ attachment: { name: 'report.pdf', type: 'application/pdf', size: 2048, id: `att_link_${i}` }, name: 'report.pdf' })
  if (kind === 'removed') return { url: 'https://example.com/x', message: null, snapshot: null, unavailable: 'preview_removed' }
  if (kind === 'unavailable') return { url: 'https://example.com/y', message: null, snapshot: null, unavailable: 'forbidden' }
  const lines = chance(0.15) ? Array.from({ length: 14 }, (_, j) => `line ${j} ${'😀'.repeat(j % 3)}`) : ['snapshot line 1', 'line 2 with e\u0301 and 😀']
  return {
    url: `https://example.com/m${i}`,
    message: chance(0.5) ? `m${int(count)}` : null,
    unavailable: null,
    snapshot: { author: pick(actors).name, text: lines.join('\n'), files },
  }
}
const botComment = (i) => {
  const status = pick(['Ready', 'Failed', 'Building', 'Canceled'])
  const project = pick(['web', 'käyttö', 'api😀'])
  return `[vc]: #hash${i}\r\n| Project | Status | Preview | Updated |\r\n| --- | --- | --- | --- |\r\n| **${project}** | ![${status}](https://vercel.com/static/status/${status.toLowerCase()}.svg) | | <relative-time datetime="2026-01-01T00:00:00.000Z">Jan 1, 2026</relative-time> |\r\n<details><summary>${i % 2} Skipped Deployment${i % 2 === 1 ? 's' : ''}</summary>\r\n| [${project}-skip](https://vercel.com/acme/skip) | ![Ignored](https://vercel.com/static/status/ignored.svg) | | <relative-time>Jan 1, 2026</relative-time> |\r\n</details>`
}
function mentionText(actor, extra) {
  if (chance(0.5)) return `@[${actor.id}]${extra}`
  return `(@[${actor.id}])${extra}`
}
const pieces = (i) => {
  const a = pick(actors)
  const m = mentionText(pick(actors), pick([',', '.', ':', '!', '']))
  const picks = [
    () => `normal ${i} ${pick(emojis)} ${m} ${'käyttö'.repeat(1 + int(2))}`,
    () => `> quote line ${i}\n> ${m} and ${pick(emojis)}`,
    () => `- item ${i}\n  - nested ${m}\n1. numbered ${pick(emojis)}`,
    () => `table\n| A | B |\n| --- | --- |\n| ${m} | ${pick(emojis)} |`,
    () => `inline \`@[${actorId(pick(actors))}]\` and ${m}`,
    () => "`a ```x\ny``` " + m + " b`",
    () => "before\n```\n@[" + actorId(pick(actors)) + "]\n```\nafter",
    () => "before\n~~~\n@[" + actorId(pick(actors)) + "]\n~~~\nafter",
    () => "````\n```\nnested " + m + "\n```\n````",
    () => "unclosed\n```js\n" + m + "\nno close",
    () => "> ```\n> quoted " + m + "\n> ```",
    () => "- ```\n  item " + m + "\n  ```",
    () => `json block\n\`\`\`json#sandbox@1\n{"b":1,"2":1,"1":1,"k":"${m.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"}\n\`\`\`\nafter`,
    () => `tilde json\n~~~json#sandbox@1\n{"z":[1,2,{"a":true}],"a":"käyttö"}\n~~~\nafter`,
    () => `invalid json block\n\`\`\`json#sandbox@1\nnot json ${i} ${m}\n\`\`\`\nafter`,
    () => `unknown schema block\n\`\`\`json#bad-id\n{"x":1}\n\`\`\`\nafter ${m}`,
    () => `crlf one ${i}\r\ncrlf two ${m}\r\n`,
    () => `long ${pad(90)} ${m}`,
    () => `emoji ${'😀'.repeat(5 + int(15))} ${m}`,
    () => `marks e\u0301 a\u0308 käyttö ${m}`,
  ]
  return pick(picks)()
}

function parseValidBlock(text) {
  if (!text.includes('json#sandbox@1')) return []
  const match = text.match(/\{[\s\S]*?\}/)
  if (!match) return []
  try { return [{ schema: 'sandbox', version: 1, data: JSON.parse(match[0]) }] } catch { return [] }
}

const messages = []
const rootIds = []
for (let i = 0; i < count; i++) {
  const id = `m${i}`
  const root = i % 5 === 0 || chance(0.12)
  if (root) rootIds.push(id)
  let re = null
  if (!root) {
    if (rootIds.length > 0 && !chance(0.18)) re = pick(rootIds)
    else re = pick(['ghost-a', 'ghost-b', 'ghost-c'])
  }
  const a = pick(actors)
  const taskState = i % 7 === 0 ? taskStates[Math.floor(i / 7) % taskStates.length] : (chance(0.18) ? pick(taskStates) : null)
  const task = taskState ? taskFor(i, a, taskState) : null
  if (task && chance(0.2)) task.owner = actorId(pick(actors))
  let text = pieces(i)
  let blocks = parseValidBlock(text)
  if (text.includes('invalid json block') && chance(0.5)) blocks = [{ schema: 'sandbox', version: 1, data: {} }]
  if (chance(0.25) && !blocks.length) text += ` ${mentionText(pick(actors), '')}`
  const msg = {
    id,
    channel: pick(['dev', 'ops', 'dev/alerts', 'käyttö']),
    re,
    text,
    deleted: chance(0.08),
    labels: labelObj(i, taskState),
    reactions: reactionObj(i),
    author: chance(0.08) ? null : actorFor(a),
    by: byFor(a),
    createdAt: iso(-int(600) * 60000 - 1000),
    editedAt: chance(0.2) ? iso(-int(100) * 60000) : null,
    schedule: chance(0.08) ? { id: `s${i}` } : null,
    task,
    attachments: attachments(i),
    links: chance(0.25) ? [linkFor(i)] : [],
    undelivered: chance(0.08) ? { slack: 'not delivered' } : {},
    blocks,
  }
  if (chance(0.04)) {
    msg.by = byFor(actors[5])
    msg.author = actorFor(actors[5])
    msg.text = botComment(i)
    msg.blocks = []
  }
  messages.push(msg)
}

const names = new Map(Object.entries(known))
for (const m of messages) names.set(m.by.actor, fmt.authorName(m))
const handles = new Map(Object.entries(mentioned))
for (const m of messages) if (m.author && typeof m.author === 'object') handles.set(m.by.actor, m.author.handle)
const expectedMessages = messages.map((m) => outBytes(fmt.formatMessage(m, { reply: m.re !== null, names, handles })))
const expectedThreads = outBytes(fmt.formatThreads(messages, new Map(Object.entries(known)), new Map(Object.entries(mentioned))))

const doc = { seed, count, now_ms: NOW, messages, known, mentioned, expected_messages: expectedMessages, expected_threads: expectedThreads }
fs.writeFileSync(outPath, JSON.stringify(doc, null, 2) + '\n')
fs.rmSync(staged.tmp, { recursive: true, force: true })
console.log(JSON.stringify({ out: outPath, seed, count, perMessageBytes: expectedMessages.reduce((n, s) => n + Buffer.byteLength(s), 0), threadsBytes: Buffer.byteLength(expectedThreads) }))
