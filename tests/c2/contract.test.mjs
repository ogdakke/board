import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const json = (relative) => JSON.parse(readFileSync(new URL(relative, import.meta.url), 'utf8'))
const inventory = json('../../src/contracts/domain/routes.v1.json')
const fixture = json('./fixtures.json')
const checks = json('./upstream-conformance-index.json')

test('contract fixtures use one immutable upstream pin', () => {
  assert.match(inventory.upstream.commit, /^[a-f0-9]{40}$/)
  assert.equal(inventory.upstream.commit, fixture.upstreamCommit)
  assert.equal(inventory.upstream.commit, checks.commit)
  assert.equal(inventory.contract, fixture.contract)
})

test('inventory records exact method/path pairs without claiming support', () => {
  assert.equal(inventory.routes.length, 84)
  assert.equal(new Set(inventory.routes.map(r => r.method + ' ' + r.path)).size, 84)
  assert.equal(new Set(inventory.routes.map(r => r.id)).size, 84)
  assert.equal(inventory.routes.filter(r => r.target === 'v1_candidate').length, 44)
  assert.ok(inventory.routes.every(r => r.status === 'unimplemented'))
  for (const c of fixture.cases)
    assert.ok(inventory.routes.some(r => r.id === c.route), c.id)
  assert.equal(new Set(fixture.cases.map(c => c.id)).size, fixture.cases.length)
})

test('acceptance inventory reports not run rather than pass', () => {
  assert.equal(checks.checks.length, 138)
  assert.ok(checks.checks.every(c => c.status === 'not_run'))
  for (const group of ['core', 'paging', 'search', 'tasks', 'inbox', 'attachments'])
    assert.ok(checks.checks.some(c => c.group === group))
})

test('channel examples fit the declared path shape', () => {
  const shape = /^[a-z0-9][a-z0-9_-]*(?:\/[a-z0-9][a-z0-9_-]*)*$/
  for (const p of fixture.channelPaths.valid) assert.ok(shape.test(p), p)
  for (const p of fixture.channelPaths.invalid) assert.ok(!shape.test(p), p)
})

test('wire examples distinguish message, root, nested reply, and thread IDs', () => {
  const { root, reply, nested, tombstone } = fixture.messages
  assert.equal(root.re, null)
  assert.equal(root.replyTo, null)
  assert.equal(reply.re, root.id)
  assert.equal(reply.replyTo, null)
  assert.equal(nested.re, root.id)
  assert.equal(nested.replyTo, reply.id)
  assert.equal(nested.thread, root.thread)
  assert.notEqual(root.id, root.thread)
  assert.equal(tombstone.id, reply.id)
  assert.deepEqual(tombstone.labels, {})
  assert.deepEqual(tombstone.attachments, [])
})

test('transition coverage is explicit and terminal transitions are restricted', () => {
  const states = new Set(['absent', 'waiting', 'ready', 'claimed', 'blocked', 'completed', 'failed', 'canceled'])
  for (const [operation, from, to] of fixture.transitions) {
    assert.ok(operation && states.has(from) && states.has(to))
    assert.ok(!['completed','canceled'].includes(from))
    if (['complete','fail','renew','release','expire'].includes(operation)) assert.equal(from, 'claimed')
  }
  assert.equal(fixture.errors.claim_lost, 409)
  assert.equal(fixture.errors.invalid_needs, 400)
})
