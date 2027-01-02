// Generate Blood engine oracle tests from Board's real sync engine with a fake
// provider and an in-memory board backend. Usage:
//   node upstream-engine-oracle.mjs <pinned-board-checkout> <runtime-board-root>
// The pinned checkout must be Board 4909290067f3c647939959e795be4f6fce93d401;
// the runtime copy provides the same engine.ts (source bytes verified) plus its
// installed node_modules. No network, database, credential or production code.
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import assert from 'node:assert/strict'

const repo = process.argv[2]
const runtime = process.argv[3] ?? '/tmp/opencode/atlas-slack-review-runtime'
assert(repo, 'usage: node upstream-engine-oracle.mjs <pinned-board-checkout> [runtime-board-root]')
const sha = '4909290067f3c647939959e795be4f6fce93d401'
assert.equal(execFileSync('git', ['-C', repo, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(), sha)
const pinnedEngine = execFileSync('git', ['-C', repo, 'show', `${sha}:packages/board/src/sync/engine.ts`], { encoding: 'utf8' })
assert.equal(readFileSync(`${runtime}/board/packages/board/src/sync/engine.ts`, 'utf8'), pinnedEngine)
const { createSyncEngine } = await import(pathToFileURL(`${runtime}/board/packages/board/src/sync/engine.ts`).href)
const { HttpError } = await import(pathToFileURL(`${runtime}/board/packages/board/src/server/errors.ts`).href)

const canonical = (v) => Array.isArray(v) ? `[${v.map(canonical).join(',')}]` : v !== null && typeof v === 'object' ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(',')}}` : JSON.stringify(v)
const bstr = (s) => JSON.stringify(s.replace('$', '\\u{24}'))

function world({ singleReaction = false } = {}) {
  const state = {
    messages: new Map(), extMessages: new Map(), extThreads: new Map(), boardThreads: new Map(),
    copies: new Map(), receipts: [], ops: [], calls: [], errors: new Map(), postSeq: 0,
  }
  const key = (t, m) => `${t}|${m}`
  const notFound = () => new HttpError(404, 'not_found', 'not found')
  const addBoardMessage = (id, opts = {}) => {
    const m = { id, thread: opts.thread ?? id, re: opts.re ?? null, channel: opts.channel ?? 'firehose', text: opts.text ?? id,
      noSync: opts.noSync ?? false, deleted: opts.deleted ?? false, from: opts.from ?? null, origin: opts.origin ?? null,
      labels: opts.labels ?? {}, attachments: [], links: [], reactions: {}, replies: 0,
      createdAt: '2027-01-01T00:00:00.000Z', updatedAt: '2027-01-01T00:00:00.000Z',
      by: { actor: opts.actor ?? 'board:user:1', principal: opts.actor ?? 'board:user:1' } }
    state.messages.set(id, m)
    if (m.re === null) {
      state.boardThreads.set(id, { thread: id, root: id, channel: m.channel, targets: [], external: {} })
    }
    return m
  }
  const backend = {
    async me(caller) { return { principal: 'board:sync' } },
    async actors(caller) { return { actors: [], next: null } },
    async syncFind(caller, q) {
      if (q.post) return { thread: null, message: null }
      let thread = null, message = null
      if (q.thread !== undefined) {
        if (q.message === undefined) thread = state.extThreads.get(q.thread) ?? null
        message = q.message === undefined ? null : state.extMessages.get(key(q.thread, q.message)) ?? null
      }
      return { thread, message }
    },
    async syncThread(caller, { thread }) {
      const t = state.boardThreads.get(thread)
      if (!t) throw new HttpError(404, 'thread_not_found', 'no thread')
      return { thread, root: t.root, channel: t.channel, targets: [...t.targets], external: { ...t.external } }
    },
    async message(caller, { id }) {
      const m = state.messages.get(id)
      if (!m) throw notFound()
      return { message: m, replies: [...state.messages.values()].filter((x) => x.re === id) }
    },
    async syncCopies(caller, { message }) {
      const copies = {}
      for (const id of message) copies[id] = Object.fromEntries(Object.entries(state.copies.get(id) ?? {}).map(([k, v]) => [k, { ...v }]))
      return { copies }
    },
    async syncImport(caller, body) {
      state.ops.push(JSON.parse(JSON.stringify(body)))
      const op = body.op
      if (op === 'post') {
        let id = body.id
        if (id && state.extMessages.byId?.has(id)) return { message: state.extMessages.byId.get(id) }
        id = id ?? `board-${state.messages.size + 1}`
        const re = body.re === undefined ? null : String(body.re)
        if (body.re !== undefined && !state.messages.has(re)) throw notFound()
        const rootMsg = re === null ? null : state.messages.get(re)
        const channel = body.channel ?? rootMsg?.channel ?? 'firehose'
        const m = addBoardMessage(id, { thread: re ?? id, re, channel, text: body.text, noSync: body.noSync ?? false, from: body.from ?? null, origin: body.origin ?? null, labels: body.labels ?? {}, actor: body.author?.id })
        if (body.origin) {
          const o = body.origin
          if (re === null) {
            state.extThreads.set(o.thread, id)
            if (o.subthread) state.extMessages.set(key(o.subthread, o.message), id)
          }
          state.extMessages.set(key(o.subthread ?? o.thread, o.message), id)
        }
        return { message: id }
      }
      const id = body.origin ? state.extMessages.get(key(body.origin.thread, body.origin.message)) ?? null : body.message ?? null
      const m = id ? state.messages.get(id) : null
      if (!m) return { message: null }
      if (op === 'edit') m.text = body.text
      else if (op === 'delete') m.deleted = true
      else if (op === 'links') m.links = body.links ?? []
      else if (op === 'react') {
        const arr = m.reactions[body.emoji] ?? []
        if (body.remove) m.reactions[body.emoji] = arr.filter((a) => a !== body.author.id)
        else if (!arr.includes(body.author.id)) { arr.push(body.author.id); m.reactions[body.emoji] = arr }
      } else if (op === 'labels') {
        for (const [k, v] of Object.entries(body.set ?? {})) m.labels[k] = v
        for (const k of body.unset ?? []) delete m.labels[k]
      }
      return { message: id }
    },
    async syncReceipt(caller, body) {
      state.receipts.push(JSON.parse(JSON.stringify(body)))
      if (body.kind === 'thread') {
        const m = state.messages.get(body.message)
        if (!m) throw notFound()
        const t = state.boardThreads.get(m.thread) ?? state.boardThreads.get(m.id)
        if (!t) throw notFound()
        if (!t.targets.includes(body.target)) t.targets.push(body.target)
        return { ok: true }
      }
      const m = state.messages.get(body.message)
      if (!m) throw notFound()
      if (body.kind === 'message') {
        const c = state.copies.get(m.id) ?? {}
        c[body.target] = { thread: body.external.thread, message: body.external.message, ...(body.files !== undefined ? { files: body.files } : {}) }
        state.copies.set(m.id, c)
        const t = state.boardThreads.get(m.thread) ?? state.boardThreads.get(m.id)
        if (t) t.external[body.target] = body.external.thread
      } else if (body.kind === 'files') {
        const c = state.copies.get(m.id)?.[body.target]
        if (c) c.files = body.files
      }
      return { ok: true }
    },
  }
  const provider = {
    platform: 'slack', name: 'slack', canStartThreads: true, singleReaction, postsWithFiles: false, uploadsFiles: false,
    async resolveChannel(n) { return n },
    async resolveTarget(t) { return { target: t, channel: t, kind: 'channel' } },
    async complete(e) { return e },
    event({ id, key, event, raw }) { return { ...event, id, platform: 'slack', key, raw } },
    render(input) { return input.message.text },
    async sync(ctx) { if (ctx.direction === 'in') await ctx.import('firehose', provider._overrides ?? {}); else await ctx.deliver() },
    async post(thread, kind, body) {
      const seq = ++state.postSeq
      const text = body.markdown
      if (state.errors.has(`post:${text}`)) throw Object.assign(new Error(state.errors.get(`post:${text}`)), { data: { error: 'boom' } })
      state.calls.push({ action: 'post', target: thread.startsWith('slack:') ? thread : `slack:${thread}`, text })
      return { thread, message: `p${seq}` }
    },
    async edit(thread, msg, body) {
      state.calls.push({ action: 'edit', target: thread.startsWith('slack:') ? thread : `slack:${thread}`, text: body.markdown })
      return { thread, message: msg }
    },
    async delete(thread, msg) { state.calls.push({ action: 'delete', target: thread.startsWith('slack:') ? thread : `slack:${thread}` }) },
    async react(thread, msg, emoji, added) { state.calls.push({ action: 'react', target: thread.startsWith('slack:') ? thread : `slack:${thread}`, emoji, added }) },
    async fetchRoot() { return null },
    async fetchFile() { return null },
    async respond() {},
    refusesFiles() { return false },
  }
  const engine = createSyncEngine({ slack: provider })
  engine.bind({ backend, syncedHere: async () => true, client: () => ({}) })
  return { state, backend, provider, engine, addBoardMessage, key }
}

const author = { id: 'slack:user:U1', handle: 'U1', name: 'U1', avatar: null, isBot: false }
const evMessage = (thread, message, text, more = {}) => ({ kind: 'message', channel: 'slack:C1', thread, subthread: null, message, isRoot: message === thread.split(':').pop(), text, context: null, author, ...more })
const inboundScenarios = [
  { name: 'root-reply-edit-delete-reaction', steps: [
    { id: 'd1', event: evMessage('slack:C1:100', '100', 'root text') },
    { id: 'd1', event: evMessage('slack:C1:100', '100', 'root text') },
    { id: 'd2', event: evMessage('slack:C1:100', '101', 'reply text', { isRoot: false }) },
    { id: 'd3', event: { kind: 'edited', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '100', text: 'root edited', author } },
    { id: 'd4', event: { kind: 'edited', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '100', text: 'root edited', author } },
    { id: 'd5', event: { kind: 'deleted', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '101' } },
    { id: 'd6', event: { kind: 'deleted', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '999' } },
    { id: 'd7', event: { kind: 'reaction', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '100', emoji: 'eyes', added: true, author } },
    { id: 'd8', event: { kind: 'reaction', channel: 'slack:C1', thread: 'slack:C1:100', subthread: null, message: '100', emoji: 'eyes', added: false, author } },
  ] },
  { name: 'reply-noSync-override', overrides: { noSync: true }, steps: [
    { id: 'n1', event: evMessage('slack:C9:900', '900', 'root') },
    { id: 'n2', event: evMessage('slack:C9:900', '901', 'kept locally', { isRoot: false }) },
  ] },
  { name: 'single-reaction-replaces-held', singleReaction: true, steps: [
    { id: 's1', event: evMessage('slack:C7:700', '700', 'react to me') },
    { id: 's2', event: { kind: 'reaction', channel: 'slack:C7', thread: 'slack:C7:700', subthread: null, message: '700', emoji: 'eyes', added: true, author } },
    { id: 's3', event: { kind: 'reaction', channel: 'slack:C7', thread: 'slack:C7:700', subthread: null, message: '700', emoji: 'fire', added: true, author } },
  ] },
]
const outbound = []
{
  // backfill root + replies in order, skipping noSync/deleted replies
  const w = world()
  w.addBoardMessage('root', { text: 'root' })
  w.addBoardMessage('r1', { thread: 'root', re: 'root', text: 'reply one' })
  w.addBoardMessage('r2', { thread: 'root', re: 'root', text: 'skipped' }).noSync = true
  w.addBoardMessage('r3', { thread: 'root', re: 'root', text: 'reply two' })
  w.state.boardThreads.get('root').targets.push('slack:C2')
  await w.engine.deliver({ type: 'thread.synced', payload: { thread: 'root', target: 'slack:C2', kind: 'channel' } }, { attempt: 1 })
  outbound.push({ name: 'thread-backfill-order-and-noSync', kind: 'plan', calls: w.state.calls })
}
{
  // existing root/reply copies skip root/known reply, self-echo and noSync message skip
  const w = world()
  w.addBoardMessage('root', { text: 'root' })
  w.addBoardMessage('r1', { thread: 'root', re: 'root', text: 'reply one' })
  w.addBoardMessage('r2', { thread: 'root', re: 'root', text: 'reply two' })
  w.addBoardMessage('self', { thread: 'root', re: 'root', text: 'echo', origin: { channel: 'slack:C2', thread: 'slack:C2', subthread: null, message: 'x', context: null }, from: 'slack' })
  w.addBoardMessage('muted', { thread: 'root', re: 'root', text: 'muted', noSync: true })
  const t = w.state.boardThreads.get('root')
  t.targets.push('slack:C2'); t.external['slack:C2'] = 'slack:C2'
  w.state.copies.set('root', { 'slack:C2': { thread: 'slack:C2', message: 'p0' } })
  w.state.copies.set('r1', { 'slack:C2': { thread: 'slack:C2', message: 'p1' } })
  await w.engine.deliver({ type: 'thread.synced', payload: { thread: 'root', target: 'slack:C2', kind: 'channel' } }, { attempt: 1 })
  outbound.push({ name: 'thread-existing-copies-self-echo-noSync', kind: 'plan', calls: w.state.calls })
}
{
  // reply delivery through message.posted
  const w = world()
  w.addBoardMessage('root', { text: 'root' })
  const r = w.addBoardMessage('r1', { thread: 'root', re: 'root', text: 'late reply' })
  const t = w.state.boardThreads.get('root')
  t.targets.push('slack:C2'); t.external['slack:C2'] = 'slack:C2'
  w.state.copies.set('root', { 'slack:C2': { thread: 'slack:C2', message: 'p0' } })
  await w.engine.deliver({ type: 'message.posted', payload: { thread: 'root', noSync: false, channel: 'firehose' }, message: r }, { attempt: 1 })
  outbound.push({ name: 'reply-posted', kind: 'plan', calls: w.state.calls })
}
{
  // edit/delete/reaction deliveries and self-echo edit skip
  const w = world()
  const m = w.addBoardMessage('m1', { text: 'edited text', from: 'board' })
  const t = w.state.boardThreads.get('m1'); t.targets.push('slack:C2'); t.external['slack:C2'] = 'slack:C2'
  w.state.copies.set('m1', { 'slack:C2': { thread: 'slack:C2', message: 'p1' } })
  await w.engine.deliver({ type: 'message.edited', payload: { id: 'm1', from: null, thread: 'm1' }, message: m }, { attempt: 1 })
  await w.engine.deliver({ type: 'reaction.added', payload: { id: 'm1', emoji: 'eyes', thread: 'm1', from: null }, message: m }, { attempt: 1 })
  await w.engine.deliver({ type: 'message.deleted', payload: { id: 'm1', thread: 'm1', from: null }, message: { ...m, deleted: true } }, { attempt: 1 })
  outbound.push({ name: 'change-edit-react-delete', kind: 'plan', calls: w.state.calls })
}
{
  // retry settlement attempts 1,4,5,11
  const settle = []
  for (const attempt of [1, 4, 5, 11]) {
    const w = world()
    w.addBoardMessage('root', { text: 'root' })
    w.addBoardMessage('r1', { thread: 'root', re: 'root', text: 'fails' })
    const t = w.state.boardThreads.get('root'); t.targets.push('slack:C2')
    w.state.errors.set('post:fails', 'temporary')
    // root posts first; make root succeed but reply fail: errors keyed text.
    let error = null
    try { await w.engine.deliver({ type: 'thread.synced', payload: { thread: 'root', target: 'slack:C2', kind: 'channel' } }, { attempt }) }
    catch (e) { error = e.message }
    const failed = w.state.receipts.some((x) => x.kind === 'failed')
    settle.push({ attempt, result: error ? 'retry' : failed ? 'gave_up_failed_receipt' : 'none' })
  }
  outbound.push({ name: 'delivery-settle-attempts', kind: 'settle', settle })
}

let blood = `namespace plasma.sync

// Generated by tests/bridge/engine/upstream-engine-oracle.mjs from Board
// 4909290067f3c647939959e795be4f6fce93d401 real sync engine with a fake
// provider/backend. Expected values are oracle output, not this port's.

priv fn eo_summary(plan:Vec<std.json.Value>)->str {
    let arr:Vec<std.json.Value>=[]
    for a in plan {
        let act=str_from(a,"action")
        match act {
            "post"=>arr.push(jobj([("action",jstr("post")),("target",jstr(str_from(a,"target"))),("text",jstr(str_from(a,"text")))])),
            "edit"=>arr.push(jobj([("action",jstr("edit")),("target",jstr(str_from(a,"target"))),("text",jstr(str_from(a,"text")))])),
            "delete"=>arr.push(jobj([("action",jstr("delete")),("target",jstr(str_from(a,"target")))])),
            "react"=>arr.push(jobj([("action",jstr("react")),("target",jstr(str_from(a,"target"))),("emoji",jstr(str_from(a,"emoji"))),("added",jbool(bool_from(a,"added",false)))])),
            "delete_files"=>arr.push(jobj([("action",jstr("delete_files")),("target",jstr(str_from(a,"target"))),("files",cfield(a,"files")??jarr([]))])),
            _=>{},
        }
    }
    canonical_json(jarr(arr))
}
priv fn eo_msg(id:str,text:str)->EMessage {
    EMessage{id:id.clone(),channel:"firehose",thread:id.clone(),re:.None,text:text.clone(),no_sync:false,deleted:false,from:.None,origin_channel:.None,origin_thread:.None,origin_message:.None,labels:[],reactions:[]}
}
priv fn eo_reply(id:str,root:str,text:str)->EMessage {
    EMessage{id:id.clone(),thread:root.clone(),re:.Some(root.clone()),channel:"firehose",text:text.clone(),no_sync:false,deleted:false,from:.None,origin_channel:.None,origin_thread:.None,origin_message:.None,labels:[],reactions:[]}
}
`
for (const sc of inboundScenarios) {
  const w = world({ singleReaction: !!sc.singleReaction })
  w.provider._overrides = sc.overrides ?? {}
  for (const step of sc.steps) await w.engine.receive('slack', { event: step.event, raw: {} }, { id: step.id, attempt: 1 })
  blood += `test "engine oracle inbound ${sc.name}" {\n`
  blood += `    let expected=${bstr(canonical(w.state.ops))}\n`
  blood += `    let st=engine_empty()\n`
  blood += `    let all:Vec<std.json.Value>=[]\n`
  for (let si = 0; si < sc.steps.length; si++) {
    const step = sc.steps[si]
    blood += `    let ev${si}=parse_payload(${bstr(JSON.stringify(step.event))})\n`
    blood += `    let res${si}=engine_receive(st.clone(),"slack","slack",${bstr(step.id)},ev${si},.Some("firehose".clone()),${sc.overrides?.noSync ? 'true' : 'false'},${sc.singleReaction ? 'true' : 'false'})\n`
    blood += `    st=res${si}.0\n`
    blood += `    for op in res${si}.1 {all.push(op.clone())}\n`
  }
  blood += `    assert canonical_events(all)==expected\n`
  blood += `}\n`
}
const summaryCalls = (calls) => canonical(calls.map((c) => c.action === 'post' || c.action === 'edit' ? { action: c.action, target: c.target, text: c.text } : c.action === 'delete' ? { action: c.action, target: c.target } : { action: c.action, target: c.target, emoji: c.emoji, added: c.added }))
for (const o of outbound) {
  if (o.kind === 'plan') {
    const expected = summaryCalls(o.calls)
    blood += `test "engine oracle outbound ${o.name}" {\n`
    if (o.name === 'thread-backfill-order-and-noSync') {
      blood += `    let st=engine_empty()\n`
      blood += `    st.messages.push(eo_msg("root","root"))\n`
      blood += `    st.messages.push(eo_reply("r1","root","reply one"))\n`
      blood += `    let r2=eo_reply("r2","root","skipped")\n`
      blood += `    r2.no_sync=true\n`
      blood += `    st.messages.push(r2)\n`
      blood += `    st.messages.push(eo_reply("r3","root","reply two"))\n`
      blood += `    st=engine_attach_target(st.clone(),"root","slack:C2",.None)\n`
      blood += `    assert eo_summary(engine_backfill_plan(st.clone(),"root","slack:C2"))==${bstr(expected)}\n`
    } else if (o.name === 'thread-existing-copies-self-echo-noSync') {
      blood += `    let st=engine_empty()\n`
      blood += `    st.messages.push(eo_msg("root","root"))\n`
      blood += `    st.messages.push(eo_reply("r1","root","reply one"))\n`
      blood += `    st.messages.push(eo_reply("r2","root","reply two"))\n`
      blood += `    let selfm=eo_reply("self","root","echo")\n`
      blood += `    selfm.from=.Some("slack".clone())\n`
      blood += `    selfm.origin_thread=.Some("slack:C2".clone())\n`
      blood += `    st.messages.push(selfm)\n`
      blood += `    let muted=eo_reply("muted","root","muted")\n`
      blood += `    muted.no_sync=true\n`
      blood += `    st.messages.push(muted)\n`
      blood += `    st=engine_attach_target(st.clone(),"root","slack:C2",.Some("slack:C2".clone()))\n`
      blood += `    st=engine_record_copy(st.clone(),"root","slack:C2","slack:C2","p0",.None)\n`
      blood += `    st=engine_record_copy(st.clone(),"r1","slack:C2","slack:C2","p1",.None)\n`
      blood += `    assert eo_summary(engine_backfill_plan(st.clone(),"root","slack:C2"))==${bstr(expected)}\n`
    } else if (o.name === 'reply-posted') {
      blood += `    let st=engine_empty()\n`
      blood += `    st.messages.push(eo_msg("root","root"))\n`
      blood += `    st.messages.push(eo_reply("r1","root","late reply"))\n`
      blood += `    st=engine_attach_target(st.clone(),"root","slack:C2",.Some("slack:C2".clone()))\n`
      blood += `    st=engine_record_copy(st.clone(),"root","slack:C2","slack:C2","p0",.None)\n`
      blood += `    assert eo_summary(engine_deliver_message_plan(st.clone(),"r1","slack:C2"))==${bstr(expected)}\n`
    } else if (o.name === 'change-edit-react-delete') {
      blood += `    let st=engine_empty()\n`
      blood += `    let m=eo_msg("m1","edited text")\n`
      blood += `    m.from=.Some("board".clone())\n`
      blood += `    st.messages.push(m)\n`
      blood += `    st=engine_attach_target(st.clone(),"m1","slack:C2",.Some("slack:C2".clone()))\n`
      blood += `    st=engine_record_copy(st.clone(),"m1","slack:C2","slack:C2","p1",.None)\n`
      blood += `    let all:Vec<std.json.Value>=[]\n`
      blood += `    for a in engine_deliver_change_plan(st.clone(),"message.edited","m1","",false,"") {all.push(a.clone())}\n`
      blood += `    for a in engine_deliver_change_plan(st.clone(),"reaction.added","m1","eyes",true,"eyes") {all.push(a.clone())}\n`
      blood += `    for a in engine_deliver_change_plan(st.clone(),"message.deleted","m1","",false,"") {all.push(a.clone())}\n`
      blood += `    assert eo_summary(all)==${bstr(expected)}\n`
    }
    blood += `}\n`
  } else if (o.kind === 'settle') {
    blood += `test "engine oracle outbound ${o.name}" {\n`
    for (const row of o.settle) {
      blood += `    assert engine_delivery_settle(${row.attempt}u64,true,true)==${bstr(row.result)}\n`
    }
    blood += `}\n`
  }
}
process.stdout.write(blood)
