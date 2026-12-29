import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const json = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'))
const contract = json('../../design/contract.v1.json')
const upstream = json('../../src/contracts/domain/routes.v1.json')
const fixtures = json('./scenarios.json')
const ids = new Map(upstream.routes.map(r => [r.id, r]))
const getApi = (o) => [...(o.api ?? []), ...(o.conditionalApi ?? [])]

test('design inventory is explicitly non-production, versioned and owner-separated', () => {
  assert.equal(contract.contract, '1.0.0')
  assert.equal(contract.implementationClaim, false)
  assert.equal(contract.status, 'proposal')
  assert.equal(fixtures.status, 'fixture-design-not-run')
  assert.deepEqual(Object.keys(contract.owners).sort(), ['U1','U2','U3','U4','coordinator'].sort())
  assert.equal(new Set(contract.routes.map(r=>r.path)).size, contract.routes.length)
  assert.equal(new Set(contract.routes.map(r=>r.id)).size, contract.routes.length)
  for (const route of contract.routes) {
    assert(route.path.startsWith(contract.uiPrefix+'/'))
    assert(contract.owners[route.owner])
  }
})

test('all candidate operation references match pinned C2 v1 inventory; no optional/deferred API claims', () => {
  assert.equal(upstream.contract, '1.0.0')
  assert.equal(upstream.upstream.commit, 'b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478')
  for (const reference of [...contract.routes.flatMap(getApi), ...contract.cli.commands.flatMap(getApi)]) {
    assert.equal(ids.get(reference)?.target, 'v1_candidate', reference)
  }
  for (const policy of Object.values(contract.taskStates)) {
    for (const reference of [...policy.work,...policy.manage,...(policy.conditional ?? [])]) {
      assert.equal(ids.get(reference)?.target, 'v1_candidate', reference)
    }
  }
})

test('route parameters are opaque/specified and never hold secrets or private free text', () => {
  const permitted = new Set([...contract.routeParameters.opaque, ...contract.routeParameters.serverValidated])
  const unsafe = new Set(contract.routeParameters.ephemeralSensitive)
  for (const route of contract.routes) {
    for (const param of route.params) {
      assert(permitted.has(param), `${route.id}: ${param}`)
      assert(!unsafe.has(param))
    }
    if (!['signIn','workspaces'].includes(route.id)) assert(route.params.includes('workspace'))
  }
  // Real URLSearchParams preserves opaque UTF-8 bytes incl path-like values.
  const value = 'a/b?x=y#z+ %💡'
  const params = new URLSearchParams({workspace:value})
  assert.equal(new URLSearchParams(params.toString()).get('workspace'), value)
  assert(!contract.routes.find(r=>r.id==='search').params.includes('q'))
})

test('permission-sensitive API references remain conditional; claim proof gates work', () => {
  assert.deepEqual(Object.keys(contract.taskStates), ['waiting','ready','claimed','blocked','completed','failed','canceled'])
  assert.deepEqual(contract.taskStates.ready.work,['claimTask'])
  assert.equal(contract.taskStates.claimed.proofRequired,true)
  assert.deepEqual(contract.taskStates.claimed.work,['renewTask','releaseTask','completeTask'])
  for (const state of ['waiting','blocked','completed','failed','canceled']) assert.deepEqual(contract.taskStates[state].work,[])
  for (const state of ['completed','failed','canceled']) assert.deepEqual(contract.taskStates[state].manage,[])
  const detail = contract.routes.find(r=>r.id==='taskDetail')
  for (const reference of ['failTask','blockTask','unblockTask','reopenTask']) {
    assert(detail.conditionalApi.includes(reference))
    assert(!detail.api.includes(reference))
  }
  for (const command of ['task renew','task release','task complete']) {
    assert.equal(contract.cli.commands.find(c=>c.command===command).proofRequired,true)
  }
  assert.equal(contract.cli.rawProofInOrdinaryOutput,false)
  assert.equal(contract.cli.credentialArgv,false)
  assert.equal(contract.cli.blindRetry,false)
})

const luminance = (hex) => {
  assert.match(hex, /^#[0-9A-Fa-f]{6}$/)
  const rgb = [1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255)
  const linear = rgb.map(x=>x<=0.04045?x/12.92:((x+0.055)/1.055)**2.4)
  return 0.2126*linear[0]+0.7152*linear[1]+0.0722*linear[2]
}
const contrast = (a,b) => {
  const la=luminance(a),lb=luminance(b)
  return (Math.max(la,lb)+0.05)/(Math.min(la,lb)+0.05)
}

test('light and dark token pair contrast meets specified text/control requirements', () => {
  for (const [themeName,theme] of Object.entries(contract.themes)) {
    for (const group of Object.values(contract.contrastChecks)) {
      for (const fg of group.foregrounds) for (const bg of group.backgrounds) {
        const ratio=contrast(theme[fg],theme[bg])
        assert(ratio>=group.ratio,`${themeName} ${fg}/${bg}: ${ratio.toFixed(2)} < ${group.ratio}`)
      }
    }
  }
})

test('responsive/accessibility states and all acceptance fixtures are explicitly test-designed, not verified', () => {
  const layout=contract.layout
  assert(layout.wideMin>layout.mediumMin)
  assert(layout.mediumMin>layout.minimumTestWidth)
  assert.equal(layout.targetCssPx,44)
  assert.equal(layout.minTargetCssPx,24)
  assert(layout.focusPx>=2)
  assert(layout.bodyPx>=16)
  assert.deepEqual(layout.testWidths,[320,390,768,1280])
  assert(layout.zoomPercent.includes(200))
  assert(layout.themes.includes('forced-colors'))
  assert.equal(layout.reducedMotion,true)
  for (const state of ['loading','empty','filteredEmpty','hiddenOrMissing','signedOut','unsupported','disconnected','unknownCommit','conflict','confirmDestructive']) assert(contract.requiredStates.includes(state))
  assert.equal(new Set(fixtures.scenarios.map(s=>s.id)).size,fixtures.scenarios.length)
  for (const owner of ['U1','U2','U3','U4','Q6','shared']) assert(fixtures.scenarios.some(s=>s.owner===owner))
  for (const s of fixtures.scenarios) {
    assert.equal(s.productionVerified,false)
    assert(s.needs.length>0)
    assert(s.given && s.when && s.then.length>=2)
  }
  assert(fixtures.scenarios.some(s=>s.id==='U3-claim-race'))
  assert(fixtures.scenarios.some(s=>s.id==='X-context-switch'))
  assert(fixtures.scenarios.some(s=>s.id==='X-reconnect'))
  assert(fixtures.scenarios.some(s=>s.id==='X-revocation'))
})

test('CLI output/exit conventions preserve empty success vs errors', () => {
  assert.equal(contract.cli.prefix,'board client')
  assert.equal(contract.cli.jsonStdout,'exactlyOneJsonValue')
  assert.equal(contract.cli.exitCodes.success,0)
  for (const [name,n] of Object.entries(contract.cli.exitCodes)) if(name!=='success') assert(n>0)
  assert.equal(new Set(Object.values(contract.cli.exitCodes)).size,Object.keys(contract.cli.exitCodes).length)
  assert.equal(new Set(contract.cli.commands.map(c=>c.command)).size,contract.cli.commands.length)
})

test('visual design fixture is explicitly labeled non-running and self-contained', () => {
  const svg=readFileSync(new URL('../../design/board-wireframes.svg',import.meta.url),'utf8')
  assert.match(svg,/role="img" aria-labelledby=/)
  assert.match(svg,/not a running product/)
  assert.match(svg,/<title/)
  assert.match(svg,/<desc/)
  assert(!/<script\b/i.test(svg))
  assert(!/<image\b/i.test(svg))
  assert(!/\b(?:href|src)="https?:\/\//i.test(svg))
})
