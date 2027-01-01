// Opt-in real HTTP smoke/conformance. This modifies a disposable test workspace.
// Set BOARD_TEST_URL to its upstream-compatible API base, BOARD_TEST_TOKEN to a
// credential permitted to create a channel/posts/tasks, and optionally
// BOARD_TEST_TOKEN_2 to an independent actor allowed to claim its tasks.
// Native release gate: tests/c2/live_native.py sets a private disposable
// fixture and BOARD_C2_REQUIRE_LIVE=1; missing fixture fails rather than skips.
// No test counts as passed without a real endpoint response.
import test from 'node:test'
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'

const fixture = process.env.BOARD_C2_FIXTURE ? JSON.parse(readFileSync(process.env.BOARD_C2_FIXTURE, 'utf8')) : null
if (fixture) {
  const u = new URL(fixture.url)
  assert.equal(u.protocol,'http:')
  assert.equal(u.hostname,'127.0.0.1')
  assert.equal(u.origin,fixture.origin)
  assert.match(u.pathname,/^\/workspaces\/[A-Za-z0-9_-]+$/)
  assert.equal(fixture.actors.length,2)
  assert.ok(fixture.actors.every(a=>a.cookie && a.csrf))
  assert.notEqual(fixture.actors[0].cookie,fixture.actors[1].cookie)
}
const url = fixture?.url ?? process.env.BOARD_TEST_URL?.replace(/\/$/, '')
const token = fixture?.actors[0] ?? process.env.BOARD_TEST_TOKEN
const second = fixture?.actors[1] ?? process.env.BOARD_TEST_TOKEN_2
const enabled = url && token
if (process.env.BOARD_C2_REQUIRE_LIVE === '1') assert.ok(fixture && enabled && second,'required native fixture missing')
const api = async (method, path, body, credential = token) => {
  const headers = fixture ? { cookie: credential.cookie, ...(method === 'GET' ? {} : {origin:fixture.origin,'x-board-csrf':credential.csrf}) } : { authorization: 'Bearer ' + credential }
  const r = await fetch(url + path, {
    method,
    headers: {...headers,...(body === undefined ? {} : { 'content-type': 'application/json' }) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(15000)
  })
  const raw = await r.text()
  const value = JSON.parse(raw)
  return { status: r.status, value }
}
const ok = (r) => {
  assert.ok(r.status >= 200 && r.status < 300, 'unexpected status: ' + r.status + ' ' + (r.value?.error?.code ?? ''))
  return r.value
}
const error = (r, status, code) => {
  assert.equal(r.status, status)
  assert.equal(r.value?.error?.code, code)
}
const encoded = encodeURIComponent
const makeChannel = async () => {
  const channel = 'c2-' + randomUUID()
  ok(await api('POST','/channels',{path: channel}))
  return channel
}

test('disposable Board: post retry, nested replies, optimistic edits and tombstones', {skip: !enabled}, async () => {
  const channel = await makeChannel()
  const id = randomUUID()
  const body = {channel, text:'C2 test root', id}
  const a = ok(await api('POST','/messages',body)).message
  const b = ok(await api('POST','/messages',body)).message
  assert.equal(a.id,b.id)
  assert.equal(a.re,null)
  assert.equal(a.replyTo,null)
  assert.equal(ok(await api('POST','/messages',{...body,text:'changed request'})).message.id,a.id)
  assert.equal(ok(await api('GET','/posts/'+encoded(id))).message.id,a.id)
  if (fixture) error(await api('GET','/posts/'+encoded(id),undefined,second),404,'post_not_found')
  const replies = await Promise.all(['one','two'].map(text => api('POST','/messages',{re:a.id,after:a.id,text})))
  assert.equal(replies.filter(x=>x.status>=200&&x.status<300).length,1)
  error(replies.find(x=>x.status===409),409,'newer_message')
  const reply = replies.find(x=>x.status>=200&&x.status<300).value.message
  const nested = ok(await api('POST','/messages',{re:reply.id,text:'nested'})).message
  assert.equal(nested.re,a.id)
  assert.equal(nested.replyTo,reply.id)
  assert.equal(nested.thread,a.thread)
  const read = ok(await api('GET','/messages/'+encoded(nested.id)))
  assert.equal(read.message.id,a.id)
  assert.ok(read.replies.some(m=>m.id===nested.id))
  const version = read.message.version
  const revision = read.message.revision
  ok(await api('POST','/messages/'+encoded(a.id)+'/reactions',{emoji:'eyes'}))
  ok(await api('POST','/messages/'+encoded(a.id)+'/reactions',{emoji:'eyes'}))
  const afterReact = ok(await api('GET','/messages/'+encoded(a.id))).message
  assert.equal(afterReact.revision,revision)
  assert.ok(afterReact.version>version)
  assert.equal(afterReact.reactions.eyes.length,1)
  const edits = await Promise.all(['edit A','edit B'].map(text=>api('POST','/messages/'+encoded(a.id)+'/edit',{text,revision})))
  assert.equal(edits.filter(x=>x.status>=200&&x.status<300).length,1)
  error(edits.find(x=>x.status===409),409,'revision_conflict')
  const deleted = ok(await api('POST','/messages/'+encoded(nested.id)+'/delete',{})).message
  if (fixture) {
    assert.equal(deleted.id,nested.id); assert.equal(deleted.deleted,true); assert.equal(deleted.text,'')
    assert.equal(deleted.re,a.id); assert.equal(deleted.replyTo,reply.id)
    assert.deepEqual(deleted.labels,{}); assert.deepEqual(deleted.reactions,{})
    assert.deepEqual(deleted.attachments,[]); assert.deepEqual(deleted.links,[])
  }
  const finalThread=ok(await api('GET','/messages/'+encoded(a.id)))
  const tombstone=finalThread.replies.find(m=>m.id===nested.id)
  // Thread reads may omit deleted replies; when a tombstone is returned it cannot carry private content.
  if(tombstone){assert.equal(tombstone.deleted,true);assert.equal(tombstone.text,'');assert.deepEqual(tombstone.labels,{})}
})

test('disposable Board: claims race, stale proof fenced, dependency transition', {skip: !enabled || !second}, async () => {
  const channel = await makeChannel()
  const root = ok(await api('POST','/tasks',{channel,text:'prerequisite'})).task
  const dependent = ok(await api('POST','/tasks',{channel,text:'dependent',needs:[root.id]})).task
  assert.equal(dependent.task.state,'waiting')
  const claims=await Promise.all([token,second].map(c=>api('POST','/tasks/'+encoded(root.id)+'/claim',{lease:30},c)))
  assert.equal(claims.filter(x=>x.status>=200&&x.status<300).length,1)
  error(claims.find(x=>x.status===409),409,'task_claimed')
  const winnerIndex=claims.findIndex(x=>x.status>=200&&x.status<300)
  const winner=[token,second][winnerIndex]
  const loser=[token,second][1-winnerIndex]
  const claim=claims[winnerIndex].value.claim
  assert.equal(claim.epoch,1)
  assert.match(claim.token,/^[A-Za-z0-9_-]{43}$/)
  const read=ok(await api('GET','/messages/'+encoded(root.id)))
  assert.ok(!JSON.stringify(read).includes(claim.token))
  assert.ok(!Object.hasOwn(read.message.task.claim,'token'))
  ok(await api('POST','/tasks/'+encoded(root.id)+'/release',{epoch:claim.epoch,token:claim.token},winner))
  const next=ok(await api('POST','/tasks/'+encoded(root.id)+'/claim',{lease:30},loser)).claim
  assert.equal(next.epoch,2)
  error(await api('POST','/tasks/'+encoded(root.id)+'/complete',{epoch:claim.epoch,token:claim.token},winner),409,'claim_lost')
  ok(await api('POST','/tasks/'+encoded(root.id)+'/complete',{epoch:next.epoch,token:next.token,result:'done'},loser))
  const ready=ok(await api('GET','/messages/'+encoded(dependent.id))).message.task
  assert.equal(ready.state,'ready')
})
