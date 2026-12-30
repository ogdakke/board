"""Authored pure current-delegated trace controls; no native capture or oracle invocation."""
import ast
import copy
import importlib.util
import json
import pathlib
import re
import sqlite3
import sys
import tempfile
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[3]
VER=ROOT/'verification'
FIXTURES=VER/'tests/f14-message'
sys.path[:0]=[str(VER/'Replay'),str(VER/'Capture/Clients')]
import capture_delegated as capture
import message_roundtrip as base
import mcp_message_roundtrip as mcp
import stdio_message_roundtrip as stdio
import cli_message_roundtrip as cli
import cli_task_lifecycle as task

MARKERS={
    'sqlite':'cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de',
    'postgres':'448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208',
}
DECORATIONS={'reactions':[],'attachments':[],'labels':[],'blocks':[],'reactions_more':False}

def fixture(name):
    spec=importlib.util.spec_from_file_location('synthetic_'+name,FIXTURES/(name+'.py'))
    out=importlib.util.module_from_spec(spec);spec.loader.exec_module(out)
    return out.fixture

def install(db,p,fn):
    text=p.read_text().split('pub fn '+fn+'()',1)[1]
    statements=[json.loads(line) for line in re.findall(r'^        (".*")[,]?$',text,re.M)]
    assert statements
    for statement in statements:db.execute(statement)

def authored_db():
    db=sqlite3.connect(':memory:')
    db.execute('PRAGMA foreign_keys=ON')
    install(db,ROOT/'src/db/sqlite/schema.blood','initial_schema')
    db.executescript("""
      INSERT INTO workspaces VALUES('w','slug','Synthetic',0);
      INSERT INTO stream_heads(workspace_id) VALUES('w');
      INSERT INTO users VALUES('u',1,'Owner');
      INSERT INTO actors VALUES('h','human','u','owner','Owner',NULL,1);
      INSERT INTO actors VALUES('a','agent',NULL,'agent','Agent',NULL,1);
      INSERT INTO memberships VALUES('w','u','member','owner',1);
      INSERT INTO channels VALUES('w','c','f14-mcp',0,'workspace');
      INSERT INTO delegations VALUES('w','g','a','u',NULL,'["board:read","message:write"]',1,9999,NULL);
    """)
    install(db,ROOT/'src/db/sqlite/grant_schema.blood','grant_can_migration')
    install(db,ROOT/'src/db/sqlite/board_grant_schema.blood','board_grants_migration')
    db.execute("INSERT INTO grant_can_rules VALUES('w','g','path','f14-mcp',NULL,3,3)")
    return db

def v8_fixture(old,backend,handler,scenario):
    result=copy.deepcopy(old)
    for row in result:
        h=row['header']
        h['toolchain']=h['toolchain'].replace(
            ' v2 per-operation independent DB readback; no edit tool',
            ' v3 per-operation independent DB readback; selected post/reply/read only',
        ).replace(' v2 per-operation independent DB readback; helper SHA256=',
                  ' v3 per-operation independent DB readback; helper SHA256=')
        o=row['observation']
        if row['kind']=='durableReadback':
            o['migrations'].append([8,backend,MARKERS[backend]])
            o['authority'].update(grantUnrestricted=False,grantChannelsMatch=True)
            texts={m['id']:m['text'] for m in o['messages']}
            o['searchProjection']=[
                {k:q[k] for k in ('message','channel','updatedMs')}|
                {'projectionFormat':'unicode17-ecmascript-literal-v1','textLower':texts[q['message']].lower(),'mentionCount':0}
                for q in o['searchProjection']
            ]
        elif row['kind']=='barrier' and row['opId'] in ('oauth','local'):
            row['observation']=copy.deepcopy(handler.DCR_BOOT)
            if handler in (cli,task):row['observation']['nativeCliAuthenticatedStatus']=True
        elif row['kind']=='response':
            if 'catalog' in o:o['catalog']=list(mcp.V8_STDIO_CATALOG if handler is stdio else mcp.V8_HTTP_CATALOG)
            if 'root' in o:
                for m in [o['root'],*o['replies']]:m['decorations']=copy.deepcopy(DECORATIONS)
    return result

class DelegatedShape(unittest.TestCase):
    def test_exact_consent_and_effective_projection(self):
        with authored_db() as db:
            args=(db,'w','g','a','u','c','f14-mcp',['board:read','message:write'],3,json.loads)
            self.assertEqual(capture.selected_grant(*args),9999)
            # Same visible channel under a wildcard is not the selected DCR rule.
            # A broad/revoked/modified grant or board policy must fail readback.
            for mutation in (
                "UPDATE grant_can_rules SET pattern='*'",
                "UPDATE grant_can_rules SET permissions=1",
                "INSERT INTO grant_can_rules VALUES('w','g','path','*',NULL,0,3)",
                "UPDATE delegations SET revoked_ms=1",
                "DELETE FROM board_grant_principals WHERE kind='all-apps'",
                "UPDATE board_grant_can SET permissions=1,written=1",
            ):
                db.execute('SAVEPOINT changed')
                db.execute(mutation)
                with self.assertRaises(AssertionError):capture.selected_grant(*args)
                db.execute('ROLLBACK TO changed')
                db.execute('RELEASE changed')
            db.execute("UPDATE delegations SET scopes_json='[\"board:read\",\"task:read\",\"task:work\"]'")
            db.execute("UPDATE grant_can_rules SET permissions=9")
            self.assertEqual(capture.selected_grant(*args[:7],['board:read','task:read','task:work'],9,json.loads),9999)

    def test_exact_selected_public_wire(self):
        raw={k:None for k in capture.BASE_MESSAGE_FIELDS}
        raw.update(id='m',channel='f14-mcp',thread_id='m',actor_id='a',on_behalf_of='u',
                   text='F14 MCP root',deleted=False,created_ms=1,revision=1,version=1,**DECORATIONS)
        sym=lambda kind,raw:None if raw is None else 1
        self.assertEqual(capture.selected_public_message(raw,'a','u',sym)['decorations'],DECORATIONS)
        for key,value in (('reactions',[{}]),('reactions_more',0),('attachments',[{}]),('labels',[{}]),('blocks',[{}])):
            with self.assertRaises(AssertionError):capture.selected_public_message(raw|{key:value},'a','u',sym)
        without=raw.copy();without.pop('blocks')
        with self.assertRaises(AssertionError):capture.selected_public_message(without,'a','u',sym)

    def test_catalog_matches_current_native_declared_scopes_and_runtime_ports(self):
        tool_source=(ROOT/'src/mcp/tools/tools.blood').read_text()
        specs=re.findall(r'Spec\{name:"([a-z_]+)".*?scope:"([^"]+)"',tool_source)
        http=sorted(n for n,scope in specs if scope in ('board:read','message:write'))
        local=[n for n in http if not n.startswith(('board_attachment_','board_typing'))]
        self.assertEqual(http,mcp.V8_HTTP_CATALOG)
        self.assertEqual(local,mcp.V8_STDIO_CATALOG)
        self.assertEqual((len(http),len(local)),(16,12))
        self.assertIn('board.typing.Port.Live(typing)',(ROOT/'src/runtime/server.blood').read_text())
        self.assertIn('board.attachments.Files.Unavailable,board.typing.Port.Unavailable',(ROOT/'src/runtime/stdio/stdio.blood').read_text())
        for name,want,pattern in (
            ('mcp_message_sdk.mjs',http,r'const expected=(\[[^\]]+\]);'),
            ('stdio_message_sdk.mjs',local,r'assert.deepEqual\(catalog,(\[[^\]]+\])\);'),
        ):
            observed=ast.literal_eval(re.search(pattern,(VER/'Capture/Clients'/name).read_text())[1])
            self.assertEqual(observed,want)

    def test_mcp_marker_versions_are_disjoint(self):
        # Pure authored grammar controls, including the historical producer
        # shape; no actual provenance, real trace or artifact is manufactured.
        suffix='; verified native libpq SHA256='+'a'*64+'; libpqVersion=190000'
        for backend in MARKERS:
            for name,handler,local in (('mcp_roundtrip',mcp,False),('stdio_roundtrip',stdio,True)):
                for current in (False,True):
                    with self.subTest(backend=backend,client=name,current=current):
                        rows=fixture(name)(backend)
                        if current:rows=v8_fixture(rows,backend,handler,'message-roundtrip')
                        h=rows[0]['header'];mcp.require_sdk_toolchain(h,backend,current,local)
                        authored=h['toolchain'];client='mcp-stdio' if local else 'mcp-http';transport='stdio' if local else 'HTTP'
                        other=client+' message-roundtrip '+('v2 per-operation independent DB readback; no edit tool' if current else 'v3 per-operation independent DB readback; selected post/reply/read only')
                        for bad in (authored+'; '+other,authored+'; channel-create-wire=201-created-true-v4',authored+'x',authored+suffix):
                            with self.assertRaises(base.Rejected):mcp.require_sdk_toolchain({**h,'toolchain':bad},backend,current,local)
                        marker_index=authored.index('; '+client+' message-roundtrip')
                        db='SQLite' if backend=='sqlite' else 'PostgreSQL 18.7 TLS/SCRAM'
                        auth='signed A2 owner-local credential and disposable grant' if local else 'signed A2/OAuth PKCE disposable owner-agent grant'
                        # Grammar-only probe; these placeholder strings never
                        # become a witness, release manifest or native capture.
                        producer='Blood 0.0.26 immutable native artifact; actual official @modelcontextprotocol/client 2.6.0 C6 2026-07-28 MCP '+transport+'; '+auth+'; '+db+'/local'+authored[marker_index:]
                        dummy={**h,'runId':h['runId'].replace('SYNTHETIC-ONLY','0'*32),'toolchain':producer}
                        mcp.require_sdk_toolchain(dummy,backend,current,local)
                        mcp.require_sdk_toolchain({**dummy,'toolchain':producer+suffix},backend,current,local)
                        for bad in (producer+'; '+other,producer+'; channel-create-wire=201-created-true-v4',producer+suffix+suffix,producer+suffix+'x',authored):
                            with self.assertRaises(base.Rejected):mcp.require_sdk_toolchain({**dummy,'toolchain':bad},backend,current,local)

    def test_full_pure_current_and_historical_delegated_reconstruction(self):
        # Authored symbolic histories only; calling build parses JSON and returns
        # a witness. No executable Lean oracle, native service or capture runs.
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/'AUTHORED-NOT-RELEASE.jsonl'
            def reconstruct(rows,handler,case):
                path.write_text(''.join(json.dumps(row,separators=(',',':'))+'\n' for row in rows))
                return handler.build(path,case)
            for backend in MARKERS:
                for handler,name,client,scenario in (
                    (mcp,'mcp_roundtrip','mcp-http','message-roundtrip'),
                    (stdio,'stdio_roundtrip','mcp-stdio','message-roundtrip'),
                    (cli,'cli_message','cli','message-roundtrip'),
                    (cli,'cli_message','cli','restart-readback'),
                    (task,'cli_task','cli','task-lifecycle'),
                ):
                    with self.subTest(backend=backend,client=client,scenario=scenario):
                        case=f'f14.{backend}.{client}.{scenario}'
                        old=fixture(name)(backend,scenario) if handler is cli else fixture(name)(backend)
                        current=v8_fixture(old,backend,handler,scenario)
                        self.assertEqual(reconstruct(old,handler,case),reconstruct(current,handler,case))
                        stale=copy.deepcopy(current)
                        stale[0]['observation']=copy.deepcopy(old[0]['observation'])
                        with self.assertRaises(base.Rejected):reconstruct(stale,handler,case)
                        stale=copy.deepcopy(current)
                        for row,prior in zip(stale,old):row['header']['toolchain']=prior['header']['toolchain']
                        with self.assertRaises(base.Rejected):reconstruct(stale,handler,case)
                        if handler in (mcp,stdio):
                            stale=copy.deepcopy(current)
                            next(x['observation'] for x in stale if x['kind']=='response')['catalog']=list(mcp.CATALOG)
                            with self.assertRaises(base.Rejected):reconstruct(stale,handler,case)
                        if handler is not task:
                            stale=copy.deepcopy(current)
                            next(x['observation']['root'] for x in stale if x['kind']=='response' and 'root' in x['observation'])['decorations']['blocks']=[{}]
                            with self.assertRaises(base.Rejected):reconstruct(stale,handler,case)

if __name__=='__main__':unittest.main(verbosity=2)
