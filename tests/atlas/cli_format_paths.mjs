#!/usr/bin/env node
// Reproducible generator for the atlas-4 unowned path fixtures: human
// formatter bytes, JSON result documents, and validation errors/exit codes.
// Run against the pinned Board checkout, not in CI:
//   node tests/atlas/cli_format_paths.mjs --pinned /path/to/vercel/board \
//     --node-modules /path/to/tests/parity/node_modules \
//     --out tests/atlas/cli_format_paths.json
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(here, '../..')
function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`)
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback
}
const pinnedArg = arg('pinned', '/home/dw/.cache/beacon-upstream/board')
const nodeModules = path.resolve(arg('node-modules', path.join(repoRoot, 'tests/parity/node_modules')))
const outPath = path.resolve(repoRoot, arg('out', 'tests/atlas/cli_format_paths.json'))
const NOW = 1767225600000
Date.now = () => NOW

function pinnedSrc() {
  const candidates = [path.join(pinnedArg, 'packages/board/src'), path.join(pinnedArg, 'src')]
  for (const c of candidates) if (fs.existsSync(path.join(c, 'cli/format.ts'))) return c
  throw new Error(`pinned Board source with cli/format.ts not found under ${pinnedArg}`)
}
function stagePinned() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'plasma-paths-pin-'))
  const src = path.join(tmp, 'src')
  fs.cpSync(pinnedSrc(), src, { recursive: true })
  if (!fs.existsSync(path.join(nodeModules, 'zod'))) throw new Error(`zod not found in --node-modules ${nodeModules}; run npm ci --prefix tests/parity`)
  fs.symlinkSync(nodeModules, path.join(tmp, 'node_modules'), 'dir')
  return { tmp, src }
}
const staged = stagePinned()
const grants = await import(pathToFileURL(path.join(staged.src, 'cli/grants.ts')).href)
const embedded = await import(pathToFileURL(path.join(nodeModules, '@vercel/board/dist/cli-embedded.mjs')).href)
const { vb, createApp } = embedded
const outBytes = (s) => Buffer.from(s, 'utf8').toString('utf8')
const stripNl = (s) => s.endsWith('\n') ? s.slice(0, -1) : s
const iso = (ms) => new Date(NOW + ms).toISOString()

const human = []
const json = []
const errors = []
const addHuman = (name, pathName, fn, input, expected) => human.push({ name, path: pathName, fn, input, expected: outBytes(expected) })
const addJson = (name, pathName, fn, input, expected) => json.push({ name, path: pathName, fn, input, expected: outBytes(expected) })
const addError = (name, pathName, argv, got) => errors.push({
  name,
  path: pathName,
  argv,
  rc: got.code,
  stdout: got.stdout,
  stderr: got.stderr,
})
const normCli = (s) => s.replace(/\bvb\b/g, 'plasma')

const message = (over = {}) => ({
  id: '812',
  channel: 'dev',
  re: null,
  text: 'hi',
  deleted: false,
  labels: {},
  reactions: {},
  author: { name: 'ada', handle: 'ada' },
  by: { actor: 'vercel:user:u1', principal: 'vercel:user:u1', profile: null },
  createdAt: iso(-5000),
  editedAt: null,
  schedule: null,
  task: { state: 'ready', claim: null, blocked: null, result: null, reason: null, needs: [], for: null, owner: 'vercel:user:u1' },
  attachments: [],
  links: [],
  undelivered: {},
  blocks: [],
  ...over,
})
const taskMessage = (state = 'ready', extra = {}) => message({
  task: { state, claim: null, blocked: null, result: null, reason: null, needs: [], for: null, owner: 'vercel:user:u1', ...extra },
})
const claim = { epoch: 1, token: 'claim-token', until: iso(900000) }
const claims = { get: async () => claim, put: async () => {}, drop: async () => {} }
const baseBoard = {
  me: async () => ({ actor: 'vercel:user:u1', principal: 'vercel:user:u1', handle: 'ada', name: 'Ada' }),
  thread: async () => ({ message: taskMessage('blocked', { blocked: { kind: 'needs_input', reason: 'need' } }), replies: [], schedules: [] }),
  reply: async (id, options) => ({
    ...message({ id, text: options.text }),
    mentions: [{ written: '@claude', actor: { id: 'vercel:user:u1+claude', handle: 'claude', name: 'claude' } }],
  }),
  post: async (channel, options) => message({ text: options.text }),
  tasks: {
    held: () => ({
      release: async () => taskMessage('ready'),
      complete: async () => taskMessage('completed', { result: 'ok' }),
      fail: async () => taskMessage('failed', { reason: 'why' }),
      block: async () => taskMessage('blocked', { blocked: { kind: 'needs_input', reason: 'why' } }),
      renew: async () => ({ task: taskMessage('claimed'), epoch: 2, token: 't2', until: iso(1800000) }),
      block: async () => taskMessage('blocked', { blocked: { kind: 'needs_input', reason: 'why' } }),
    }),
    block: async () => taskMessage('blocked', { blocked: { kind: 'needs_input', reason: 'why' } }),
    unblock: async () => taskMessage('ready'),
    reopen: async () => taskMessage('ready'),
    assign: async (id, actor) => taskMessage('ready', { for: actor }),
    needs: async (id, needs) => taskMessage('waiting', { needs }),
    cancel: async () => taskMessage('canceled', { reason: 'why' }),
  },
  cancelSchedule: async (id, uncanceled = false) => ({
    schedule: {
      id,
      channel: 'dev',
      re: null,
      text: 'hi',
      every: null,
      until: null,
      times: null,
      state: uncanceled ? 'done' : 'canceled',
      next: null,
      sent: 0,
      attachments: [],
      createdAt: iso(0),
      canceled: uncanceled ? null : { reason: 'user', by: { actor: 'vercel:user:u1', principal: 'vercel:user:u1', profile: null } },
      author: { name: 'ada', handle: 'ada' },
      by: { actor: 'vercel:user:u1', principal: 'vercel:user:u1', profile: null },
    },
    canceled: !uncanceled,
  }),
  typing: async () => ['812'],
  listTyping: async () => [{ thread: '812', channel: 'dev', actor: { handle: 'ada', name: 'Ada' }, status: 'typing' }],
  explain: async (channel) => explanation,
}
async function runVb(argv, board = baseBoard, options = {}) {
  return await vb(board, argv, options)
}

// ---- reply ----
{
  const r = await runVb(['reply', '812', 'hi'])
  addHuman('write-reply', 'reply', 'post', {
    message: { id: '812' },
    mentions: [{ written: '@claude', actor: { id: 'vercel:user:u1+claude', handle: 'claude', name: 'claude' } }],
  }, stripNl(r.stdout))
  const rj = await runVb(['reply', '812', 'hi', '--json'])
  addJson('json-reply', 'reply', 'postResult', {
    message: message({ id: '812', text: 'hi' }),
    mentions: [{ written: '@claude', actor: { id: 'vercel:user:u1+claude', handle: 'claude', name: 'claude' } }],
  }, stripNl(rj.stdout))
}

// ---- task write confirmations ----
const taskWrites = [
  { path: 'tasks release', argv: ['tasks', 'release', '812'], outcome: 'released', json: true },
  { path: 'tasks complete', argv: ['tasks', 'complete', '812', 'ok'], outcome: 'completed', json: true },
  { path: 'tasks fail', argv: ['tasks', 'fail', '812', 'why'], outcome: 'failed', json: true },
  { path: 'tasks block', argv: ['tasks', 'block', '812', 'why', '--kind', 'needs_input'], outcome: 'blocked', json: true },
  { path: 'tasks unblock', argv: ['tasks', 'unblock', '812'], outcome: 'unblocked', json: true },
  { path: 'tasks reopen', argv: ['tasks', 'reopen', '812'], outcome: 'reopened', json: true },
  { path: 'tasks cancel', argv: ['tasks', 'cancel', '812', 'why'], outcome: 'canceled', json: true },
]
for (const one of taskWrites) {
  const board = one.path === 'tasks reopen'
    ? { ...baseBoard, thread: async () => ({ message: taskMessage('failed'), replies: [], schedules: [] }) }
    : baseBoard
  const r = await runVb(one.argv, board, { claims: () => claims })
  const inputTask = one.path === 'tasks complete'
    ? taskMessage('completed', { result: 'ok' })
    : one.path === 'tasks fail'
      ? taskMessage('failed', { reason: 'why' })
      : one.path === 'tasks block'
        ? taskMessage('blocked', { blocked: { kind: 'needs_input', reason: 'why' } })
        : one.path === 'tasks cancel'
          ? taskMessage('canceled', { reason: 'why' })
          : taskMessage('ready')
  const input = { task: inputTask, outcome: one.outcome }
  addHuman('write-' + one.path.replace(' ', '-'), one.path, 'taskOutcome', { id: '812', outcome: one.outcome }, stripNl(r.stdout))
  if (one.json) {
    const rj = await runVb([...one.argv, '--json'], board, { claims: () => claims })
    addJson('json-' + one.path.replace(' ', '-'), one.path, 'taskResult', input, stripNl(rj.stdout))
  }
}
{
  const r = await runVb(['tasks', 'assign', '812', 'Fixer'], baseBoard, { claims: () => claims })
  addHuman('write-tasks-assign', 'tasks assign', 'taskAssign', { id: '812', profile: 'Fixer' }, stripNl(r.stdout))
  const rj = await runVb(['tasks', 'assign', '812', 'fixer', '--json'], baseBoard, { claims: () => claims })
  addJson('json-tasks-assign', 'tasks assign', 'taskAssignResult', {
    task: taskMessage('ready', { for: 'vercel:user:u1+fixer' }),
    profile: 'fixer',
  }, stripNl(rj.stdout))
  const rp = await runVb(['tasks', 'assign', '812', '--pool'], baseBoard, { claims: () => claims })
  addHuman('write-tasks-unassign', 'tasks assign', 'taskAssign', { id: '812', profile: null }, stripNl(rp.stdout))
  const rpj = await runVb(['tasks', 'assign', '812', '--pool', '--json'], baseBoard, { claims: () => claims })
  addJson('json-tasks-unassign', 'tasks assign', 'taskAssignResult', {
    task: taskMessage('ready', { for: null }),
    profile: null,
  }, stripNl(rpj.stdout))
}
{
  const needs = ['813', '814']
  const r = await runVb(['tasks', 'needs', '812', '813', '#814'], baseBoard, { claims: () => claims })
  addHuman('write-tasks-needs', 'tasks needs', 'taskNeeds', { id: '812', needs }, stripNl(r.stdout))
  const rj = await runVb(['tasks', 'needs', '812', '813', '#814', '--json'], baseBoard, { claims: () => claims })
  addJson('json-tasks-needs', 'tasks needs', 'taskNeedsResult', {
    task: taskMessage('waiting', { needs }),
  }, stripNl(rj.stdout))
  const rn = await runVb(['tasks', 'needs', '812', '--none'], baseBoard, { claims: () => claims })
  addHuman('write-tasks-needs-none', 'tasks needs', 'taskNeeds', { id: '812', needs: [] }, stripNl(rn.stdout))
}
{
  const board = { ...baseBoard, thread: async () => ({ message: taskMessage('failed'), replies: [], schedules: [] }) }
  const r = await runVb(['tasks', 'unblock', '812'], board, { claims: () => claims })
  addHuman('write-tasks-unblock-unchanged', 'tasks unblock', 'taskUnchanged', { id: '812', from: 'blocked' }, stripNl(r.stdout))
  const rj = await runVb(['tasks', 'unblock', '812', '--json'], board, { claims: () => claims })
  addJson('json-tasks-unblock-unchanged', 'tasks unblock', 'taskUnchangedResult', { task: taskMessage('ready') }, stripNl(rj.stdout))
  const board2 = { ...baseBoard, thread: async () => ({ message: taskMessage('blocked'), replies: [], schedules: [] }) }
  const r2 = await runVb(['tasks', 'reopen', '812'], board2, { claims: () => claims })
  addHuman('write-tasks-reopen-unchanged', 'tasks reopen', 'taskUnchanged', { id: '812', from: 'failed' }, stripNl(r2.stdout))
}

// ---- schedule cancel ----
{
  const r = await runVb(['schedule', 'cancel', 's1'])
  addHuman('write-schedule-cancel', 'schedule cancel', 'scheduleCancel', {
    schedule: baseBoard.cancelSchedule ? (await baseBoard.cancelSchedule('s1')).schedule : {},
    canceled: true,
  }, stripNl(r.stdout))
  const rj = await runVb(['schedule', 'cancel', 's1', '--json'])
  const canceledSchedule = (await baseBoard.cancelSchedule('s1')).schedule
  addJson('json-schedule-cancel', 'schedule cancel', 'scheduleCancelResult', {
    schedule: canceledSchedule,
    canceled: true,
  }, stripNl(rj.stdout))
  const ru = await runVb(['schedule', 'cancel', 's1'], { ...baseBoard, cancelSchedule: async (id) => baseBoard.cancelSchedule(id, true) })
  addHuman('write-schedule-cancel-unchanged', 'schedule cancel', 'scheduleCancel', {
    schedule: (await baseBoard.cancelSchedule('s1', true)).schedule,
    canceled: false,
  }, stripNl(ru.stdout))
  const ruj = await runVb(['schedule', 'cancel', 's1', '--json'], { ...baseBoard, cancelSchedule: async (id) => baseBoard.cancelSchedule(id, true) })
  addJson('json-schedule-cancel-unchanged', 'schedule cancel', 'scheduleCancelResult', {
    schedule: (await baseBoard.cancelSchedule('s1', true)).schedule,
    canceled: false,
  }, stripNl(ruj.stdout))
}

// ---- typing ----
{
  const r = await runVb(['typing', '812', 'looking', '--lease', '30s'])
  addHuman('write-typing-start', 'typing', 'typingStart', {}, stripNl(r.stdout))
  const rj = await runVb(['typing', '812', 'looking', '--lease', '30s', '--json'])
  addJson('json-typing-start', 'typing', 'typingStartResult', { targets: ['812'] }, stripNl(rj.stdout))
  const rl = await runVb(['typing', 'list'])
  addHuman('write-typing-list', 'typing list', 'typing', {
    typing: [{ thread: '812', channel: 'dev', actor: { handle: 'ada', name: 'Ada' }, status: 'typing' }],
  }, stripNl(rl.stdout))
}

// ---- grants explain ----
const explanation = {
  channel: 'security/incidents',
  pattern: 'security/',
  over: ['*'],
  level: 'user',
  grants: [{
    id: 'g4',
    principals: [{ kind: 'user', userId: 'u1', email: 'ada@acme.com' }],
    can: { 'security/': ['read', 'post'] },
    capped: false,
    by: null,
    at: null,
  }],
  capped: null,
  can: ['read', 'post'],
}
baseBoard.explain = async () => explanation
const explainCases = [
  { name: 'grants-explain-default', subject: null, kind: null, answer: explanation },
  { name: 'grants-explain-user', subject: 'ada@acme.com', kind: 'user', answer: explanation },
  {
    name: 'grants-explain-over-many',
    subject: 'web in preview',
    kind: 'project',
    answer: { ...explanation, pattern: 'security/incidents/', over: ['security/', '*'], can: ['read', 'post', 'react', 'label', 'sync', 'manage'], capped: 'viewer' },
  },
  {
    name: 'grants-explain-nothing',
    subject: null,
    kind: null,
    answer: { ...explanation, pattern: null, level: null, grants: [], can: [], capped: null, over: [] },
  },
  {
    name: 'grants-explain-board-self',
    subject: 'ada@acme.com',
    kind: 'user',
    answer: { ...explanation, pattern: null, level: null, grants: [], can: ['read', 'post'], capped: null, over: [] },
  },
  {
    name: 'grants-explain-group-all',
    subject: null,
    kind: null,
    answer: {
      ...explanation,
      level: 'group',
      grants: [{ ...explanation.grants[0], id: 'g7', principals: [{ kind: 'all-users' }] }],
    },
  },
  {
    name: 'grants-explain-everyone',
    subject: null,
    kind: null,
    answer: {
      ...explanation,
      level: 'everyone',
      grants: [{ ...explanation.grants[0], id: 'g8', principals: [{ kind: 'everyone' }] }],
    },
  },
  {
    name: 'grants-explain-unlistable',
    subject: null,
    kind: null,
    answer: { ...explanation, level: 'principal', grants: [] },
  },
  {
    name: 'grants-explain-two-grants',
    subject: null,
    kind: null,
    answer: { ...explanation, grants: [explanation.grants[0], { ...explanation.grants[0], id: 'g5', principals: [{ kind: 'user', userId: 'u2', email: 'bob@acme.com' }] }] },
  },
]
for (const one of explainCases) {
  addHuman(one.name, 'grants explain', 'explain', {
    answer: one.answer,
    subject: one.subject,
    kind: one.kind,
  }, grants.explanationLine(one.answer, one.subject, one.kind))
}
{
  const rj = await runVb(['grants', 'explain', 'security/incidents', '--user', 'ada@acme.com', '--json'])
  addJson('json-grants-explain', 'grants explain', 'explainResult', { explanation }, stripNl(rj.stdout))
}

// ---- list (real pinned CLI via createApp and a fake Vercel API fetch) ----
const fixedHome = '/tmp/plasma-atlas4-home'
function runListApp(argv, body) {
  const script = `
import { createApp } from ${JSON.stringify(pathToFileURL(path.join(nodeModules, '@vercel/board/dist/cli-embedded.mjs')).href)}
const body = JSON.parse(process.env.FAKE_LIST_BODY)
globalThis.fetch = async () => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const app = createApp({ appName: 'plasma', token: 'tok', team: async () => 'team_test' })
const code = await app.run(${JSON.stringify(argv)})
process.exitCode = code
`
  return spawnSync(process.execPath, ['--input-type=module', '-e', script], {
    encoding: 'utf8',
    env: { PATH: process.env.PATH, HOME: fixedHome, LANG: 'C.UTF-8', FAKE_LIST_BODY: JSON.stringify(body) },
  })
}
{
  const bodies = {
    'list-boards': {
      boards: [
        { id: 'b1', name: 'General' },
        { id: 'b2', name: 'Very Long Board Name', visibility: 'private' },
        { id: 'b3', name: '😀 Team' },
      ],
      defaultBoardId: 'b1',
    },
    'list-empty': { boards: [], defaultBoardId: null },
  }
  for (const [name, body] of Object.entries(bodies)) {
    for (const jsonMode of [false, true]) {
      const argv = jsonMode ? ['list', '--json'] : ['list']
      const r = runListApp(argv, body)
      if (r.status !== 0) throw new Error(`list ${name} failed: ${r.stderr}`)
      if (jsonMode) addJson('json-' + name, 'list', 'boardsResult', { listed: body }, stripNl(r.stdout))
      else addHuman(name, 'list', 'boards', { listed: body }, stripNl(r.stdout))
    }
  }
}

// ---- hooks (real pinned standalone CLI with a deterministic temporary HOME) ----
const cliMjs = path.join(nodeModules, '@vercel/board/dist/cli.mjs')
function resetHome(home) {
  fs.rmSync(home, { recursive: true, force: true })
  fs.mkdirSync(home, { recursive: true, mode: 0o700 })
}
function hookLine(agent, cli = 'vb') { return `${cli} hook stop --agent ${agent} 2>/dev/null || true` }
function setupHooks(home, mixed) {
  resetHome(home)
  if (!mixed) return
  fs.mkdirSync(path.join(home, '.claude'), { recursive: true, mode: 0o700 })
  fs.writeFileSync(path.join(home, '.claude/settings.json'), JSON.stringify({
    model: 'opus',
    permissions: { allow: ['Bash(ls:*)', 'Bash(vb reply:*)', 'Bash(vb post:*)', 'Bash(vb read:*)', 'Bash(vb channels:*)', 'Bash(vb update:*)'] },
    hooks: { Stop: [{ hooks: [{ type: 'command', command: hookLine('claude'), timeout: 10 }] }] },
  }))
  fs.mkdirSync(path.join(home, '.cursor'), { recursive: true, mode: 0o700 })
  fs.writeFileSync(path.join(home, '.cursor/hooks.json'), JSON.stringify({ version: 1, hooks: { stop: [{ command: hookLine('cursor'), timeout: 10 }] } }))
  fs.writeFileSync(path.join(home, '.cursor/cli-config.json'), JSON.stringify({ permissions: { allow: ['Shell(ls)', 'Shell(vb)'] } }))
}
function runPinnedCli(argv, home, envExtra = {}) {
  return spawnSync(process.execPath, [cliMjs, ...argv], {
    encoding: 'utf8',
    env: { PATH: process.env.PATH, HOME: home, LANG: 'C.UTF-8', ...envExtra },
  })
}
{
  const mixedRows = [
    { name: 'Claude Code', removed: true, file: '~/.claude/settings.json' },
    { name: 'Codex', removed: false, file: null },
    { name: 'Cursor', removed: true, file: '~/.cursor/hooks.json' },
    { name: 'Pi', removed: false, file: null },
  ]
  setupHooks(fixedHome, true)
  const r = runPinnedCli(['hooks', 'uninstall'], fixedHome)
  if (r.status !== 0) throw new Error(`pinned hooks human failed: ${r.stderr}`)
  addHuman('write-hooks-uninstall', 'hooks uninstall', 'hooks', { rows: mixedRows }, stripNl(r.stdout))
  setupHooks(fixedHome, true)
  const rj = runPinnedCli(['hooks', 'uninstall', '--json'], fixedHome)
  if (rj.status !== 0) throw new Error(`pinned hooks json failed: ${rj.stderr}`)
  const jsonRows = [
    { agent: 'claude', outcome: 'removed', file: `${fixedHome}/.claude/settings.json` },
    { agent: 'codex', outcome: 'unchanged', file: null },
    { agent: 'cursor', outcome: 'removed', file: `${fixedHome}/.cursor/hooks.json` },
    { agent: 'pi', outcome: 'unchanged', file: null },
  ]
  addJson('json-hooks-uninstall', 'hooks uninstall', 'hooksResult', { rows: jsonRows }, stripNl(rj.stdout))
  setupHooks(fixedHome, false)
  const re = runPinnedCli(['hooks', 'uninstall'], fixedHome)
  if (re.status !== 0) throw new Error(`pinned hooks empty failed: ${re.stderr}`)
  const emptyRows = [
    { name: 'Claude Code', removed: false, file: null },
    { name: 'Codex', removed: false, file: null },
    { name: 'Cursor', removed: false, file: null },
    { name: 'Pi', removed: false, file: null },
  ]
  addHuman('write-hooks-uninstall-empty', 'hooks uninstall', 'hooks', { rows: emptyRows }, stripNl(re.stdout))
  setupHooks(fixedHome, false)
  const rh = runPinnedCli(['hook', 'stop', '--agent', 'claude'], fixedHome, {})
  if (rh.status !== 0) throw new Error(`pinned hook failed: ${rh.stderr}`)
  addHuman('write-hook-noop', 'hook', 'hookNoop', {}, rh.stdout)
  setupHooks(fixedHome, false)
  const rhj = runPinnedCli(['hook', 'stop', '--agent', 'claude', '--json'], fixedHome, {})
  if (rhj.status !== 0) throw new Error(`pinned hook json failed: ${rhj.stderr}`)
  addJson('json-hook-noop', 'hook', 'hookNoop', {}, rhj.stdout)
}

// ---- errors / exit codes from the pinned CLI ----
const errorCases = [
  { path: 'reply', argv: ['reply'] },
  { path: 'reply', argv: ['reply', '--json'] },
  { path: 'reply', argv: ['reply', '812', 'a', 'b'] },
  { path: 'reply', argv: ['reply', 'bad/id', 'x'] },
  { path: 'reply', argv: ['reply', '812'] },
  { path: 'reply', argv: ['reply', '812', 'hi', 'k=v'] },
  { path: 'reply', argv: ['reply', '812', '-', 'x'] },
  { path: 'tasks release', argv: ['tasks', 'release'] },
  { path: 'tasks release', argv: ['tasks', 'release', '812', 'x'] },
  { path: 'tasks complete', argv: ['tasks', 'complete'] },
  { path: 'tasks complete', argv: ['tasks', 'complete', '812', 'a', 'b'] },
  { path: 'tasks fail', argv: ['tasks', 'fail'] },
  { path: 'tasks fail', argv: ['tasks', 'fail', '812'] },
  { path: 'tasks fail', argv: ['tasks', 'fail', '812', '--json'] },
  { path: 'tasks fail', argv: ['tasks', 'fail', '812', '   '] },
  { path: 'tasks block', argv: ['tasks', 'block'] },
  { path: 'tasks block', argv: ['tasks', 'block', '812'] },
  { path: 'tasks unblock', argv: ['tasks', 'unblock'] },
  { path: 'tasks unblock', argv: ['tasks', 'unblock', '812', 'x'] },
  { path: 'tasks reopen', argv: ['tasks', 'reopen'] },
  { path: 'tasks reopen', argv: ['tasks', 'reopen', '812', 'x'] },
  { path: 'tasks assign', argv: ['tasks', 'assign'] },
  { path: 'tasks assign', argv: ['tasks', 'assign', '812'] },
  { path: 'tasks assign', argv: ['tasks', 'assign', '812', 'fixer', '--pool'] },
  { path: 'tasks assign', argv: ['tasks', 'assign', '812', 'a', 'b'] },
  { path: 'tasks needs', argv: ['tasks', 'needs'] },
  { path: 'tasks needs', argv: ['tasks', 'needs', '812'] },
  { path: 'tasks needs', argv: ['tasks', 'needs', '812', '--none', '813'] },
  { path: 'tasks needs', argv: ['tasks', 'needs', '812', 'bad/id'] },
  { path: 'tasks cancel', argv: ['tasks', 'cancel'] },
  { path: 'tasks cancel', argv: ['tasks', 'cancel', '812'] },
  { path: 'tasks cancel', argv: ['tasks', 'cancel', '812', '   '] },
  { path: 'grants explain', argv: ['grants', 'explain'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', 'x'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', '--everyone'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', '--everyone', '--json'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', '--user', 'a@b', '--user', 'c@d'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', '--project', 'p', '--environment', 'production,preview'] },
  { path: 'grants explain', argv: ['grants', 'explain', 'dev', '--oidc', 'https://idp', '--claim', 'sub=a', '--claim', 'sub=b'] },
  { path: 'schedule cancel', argv: ['schedule', 'cancel'] },
  { path: 'schedule cancel', argv: ['schedule', 'cancel', 's1', 'extra'] },
  { path: 'schedule cancel', argv: ['schedule', 'cancel', 'bad/id'] },
  { path: 'typing', argv: ['typing'] },
  { path: 'typing', argv: ['typing', 'bad/id', 'x'] },
  { path: 'typing', argv: ['typing', 'list', 'a', 'b'] },
  { path: 'typing', argv: ['typing', '812', 'x', '--lease', 'soon'] },
  { path: 'typing', argv: ['typing', '812', 'x', '--lease', '0s'] },
  { path: 'typing', argv: ['typing', '812', 'x', '--lease', '0s', '--json'] },
  { path: 'typing', argv: ['typing', '812', 'x', '--lease', '1.5s'] },
  { path: 'list', argv: ['list', 'extra'] },
  { path: 'list', argv: ['list', 'extra', '--json'] },
]
for (const one of errorCases) {
  const r = await runVb(one.argv)
  const name = (one.path + ' ' + one.argv.slice(one.path.split(' ').length).join(' ')).trim().replace(/\s+/g, '-')
  addError(name, one.path, one.argv, {
    code: r.code,
    stdout: normCli(r.stdout),
    stderr: normCli(r.stderr),
  })
}
// hooks validation errors from the real pinned CLI
for (const [name, argv] of [
  ['hooks-error-gone', ['hooks']],
  ['hooks-error-gone-json', ['hooks', '--json']],
  ['hooks-uninstall-unknown-agent', ['hooks', 'uninstall', 'gemini']],
  ['hooks-uninstall-unknown-agent-json', ['hooks', 'uninstall', '--json', 'gemini']],
]) {
  setupHooks(fixedHome, false)
  const r = runPinnedCli(argv, fixedHome)
  addError(name, name.startsWith('hooks-uninstall') ? 'hooks uninstall' : 'hooks', argv, {
    code: r.status,
    stdout: normCli(r.stdout),
    stderr: normCli(r.stderr),
  })
}

fs.writeFileSync(outPath, JSON.stringify({ source: 'vercel/board 4909290067f3c647939959e795be4f6fce93d401', fixedHome, human, json, errors }, null, 2) + '\n')
console.log(JSON.stringify({ out: outPath, human: human.length, json: json.length, errors: errors.length }))
