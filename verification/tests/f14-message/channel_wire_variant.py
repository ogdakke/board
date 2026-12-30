#!/usr/bin/env python3
"""Authored wire-format controls only: no service, capture, restart or Lean.
Compare the same symbolic history in historical and v4 wire formats. The raw
fresh gate tests use explicit synthetic sentinel provenance, never release
attestations. Existing immutable historical evidence is not read or modified.
"""
import copy, importlib.util, json, pathlib, sys, tempfile, unittest

HERE=pathlib.Path(__file__).resolve().parent
VERIFICATION=HERE.parents[1]
sys.path[:0]=[str(VERIFICATION/'Replay'),str(HERE)]
import message_roundtrip as http
import browser_message_roundtrip as browser
import browser_uncertain_refresh as uncertain
import task_lifecycle as task
from projection_variant import fixture, migrated

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);out=importlib.util.module_from_spec(spec);sys.modules[name]=out;spec.loader.exec_module(out);return out

gate=module('channel_wire_gate',VERIFICATION/'fresh/gate.py')
pg_http=module('channel_wire_postgres_fixture',HERE/'postgres.py')
MARKER='; channel-create-wire=201-created-true-v4'
RUNTIME='; verified native libpq SHA256='+'c'*64+'; libpqVersion=170012'

def controls():
    for db in ('sqlite','postgres'):
        yield f'f14.{db}.http.message-roundtrip',http.build_witness,fixture('challenge')() if db=='sqlite' else pg_http.synthetic_pg()
        yield f'f14.{db}.http.restart-readback',http.build_witness,fixture('restart')(pg=db=='postgres')
        yield f'f14.{db}.http.task-lifecycle',task.witness,fixture('task_lifecycle')(db)
        yield f'f14.{db}.browser.message-roundtrip',browser.build_witness,fixture('browser')(db)
        yield f'f14.{db}.browser.restart-readback',browser.build_witness,fixture('browser')(db,'restart-readback')
        yield f'f14.{db}.browser.task-lifecycle',task.witness,fixture('task_lifecycle')(db,browser=True)
        yield f'f14.{db}.browser.uncertain-refresh',uncertain.build_witness,fixture('browser_uncertain')(db)

def bootstrap(rows):
    return next(r['observation'] for r in rows if r['kind']=='response' and r['operation']=='channel.create')

def v8(rows):
    result=copy.deepcopy(rows)
    for r in result:
        if r['kind']=='durableReadback':r['observation']=migrated(r['observation'],r['header']['backend'])
    return result

def v4(rows):
    # Authored example transformation (not a capture or actual observation).
    result=v8(rows)
    for r in result:r['header']['toolchain']+=MARKER
    bootstrap(result).update(status=201,created=True)
    return result

def write(path,rows):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rows))

class ChannelWire(unittest.TestCase):
    def test_exact_formats_have_identical_selected_model_witness(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/'authored.jsonl'
            for case,replay,legacy in controls():
                with self.subTest(case=case):
                    write(path,legacy);old=replay(path,case)
                    write(path,v8(legacy));self.assertEqual(replay(path,case),old)
                    current=v4(legacy);write(path,current);self.assertEqual(replay(path,case),old)
                    # No status-based inference; historical and current fields
                    # cannot be substituted even with otherwise valid SQL.
                    for changes in ({'status':200},{'created':False},{'created':1},{'created':None}):
                        bad=copy.deepcopy(current);bootstrap(bad).update(changes);write(path,bad)
                        with self.assertRaises(http.Rejected):replay(path,case)
                    bad=copy.deepcopy(current);del bootstrap(bad)['created'];write(path,bad)
                    with self.assertRaises(http.Rejected):replay(path,case)
                    bad=copy.deepcopy(current)
                    for r in bad:r['header']['toolchain']=r['header']['toolchain'].removesuffix(MARKER)
                    write(path,bad)
                    with self.assertRaises(http.Rejected):replay(path,case)
                    bad=copy.deepcopy(legacy)
                    for r in bad:r['header']['toolchain']+=MARKER
                    bootstrap(bad).update(status=201,created=True);write(path,bad)
                    with self.assertRaises(http.Rejected):replay(path,case)
                    bad=copy.deepcopy(current);next(r for r in bad if r['opId']=='readback-op1' and r['kind']=='durableReadback')['observation']['authEpoch']+=1;write(path,bad)
                    with self.assertRaises(http.Rejected):replay(path,case)

    def test_fresh_raw_gate_requires_v4_marker_wire_and_projection(self):
        # Unlike actual provenance, these are deliberately authored sentinel
        # hashes, not a fresh artifact or verification verdict.
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/'authored.jsonl'
            for case,_,legacy in controls():
                with self.subTest(case=case):
                    client=case.split('.')[2];current=v4(legacy)
                    def run(rows,adapter):
                        rows=copy.deepcopy(rows);h=rows[0]['header']
                        for r in rows:r['header']['productSha']=r['header']['verificationSha']='a'*40
                        h=rows[0]['header'];write(path,rows)
                        cap={'id':case,'adapterVersion':adapter,'client':client,'traceRunId':h['runId'],'layer':'clientCapture','backend':h['backend'],'artifactSha256':h['binarySha256'],'traceToolchain':h['toolchain'],'recordCount':len(rows)}
                        return gate.trace_headers(path,cap,{'candidate':'a'*40},dict(h['contractSha256']))
                    self.assertTrue(run(legacy,'2')['durableReadback'])
                    self.assertTrue(run(v8(legacy),'3')['durableReadback'])
                    self.assertTrue(run(current,'4')['durableReadback'])
                    for bad in (v8(legacy),legacy):
                        with self.assertRaises(gate.GateError):run(bad,'4')
                    with self.assertRaises(gate.GateError):run(current,'3')
                    for op in ('missing','false','status'):
                        bad=copy.deepcopy(current)
                        if op=='missing':del bootstrap(bad)['created']
                        elif op=='false':bootstrap(bad)['created']=False
                        else:bootstrap(bad)['status']=200
                        with self.assertRaises(gate.GateError):run(bad,'4')
                    bad=copy.deepcopy(current)
                    for r in bad:r['header']['toolchain']+=MARKER
                    with self.assertRaises(gate.GateError):run(bad,'4')
                    bad=copy.deepcopy(current)
                    snap=next(r['observation'] for r in bad if r['kind']=='durableReadback');snap['migrations']=[m for m in snap['migrations'] if m[0]!=8]
                    with self.assertRaises(gate.GateError):run(bad,'4')

    def test_marker_suffix_and_strict_boolean(self):
        self.assertEqual(http.channel_create_toolchain('base'+MARKER+RUNTIME),('base',True))
        self.assertEqual(http.channel_create_toolchain('base'+RUNTIME),('base',False))
        self.assertEqual(gate.check_f14_channel_wire_marker('base'+MARKER,'4','browser'),'base')
        self.assertEqual(gate.check_f14_channel_wire_marker('base','3','http'),'base')
        for malformed in ('base'+MARKER+'x','base'+MARKER+MARKER,'base; channel-create-wire=201'):
            with self.assertRaises(http.Rejected):http.channel_create_toolchain(malformed)
            with self.assertRaises(gate.GateError):gate.check_f14_channel_wire_marker(malformed,'4','http')
        with self.assertRaises(gate.GateError):gate.check_f14_channel_wire_marker('base'+MARKER,'4','cli')

if __name__=='__main__':unittest.main(verbosity=2)
