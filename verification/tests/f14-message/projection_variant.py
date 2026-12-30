#!/usr/bin/env python3
"""Synthetic readback/parser controls only, no service, capture or Lean run."""
import copy
import importlib.util
import pathlib
import sqlite3
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
VERIFICATION = HERE.parents[1]
sys.path[:0] = [str(VERIFICATION / 'Replay'), str(VERIFICATION / 'Capture/Clients')]
import message_roundtrip as browser_replay
import mcp_message_roundtrip as mcp_replay
import task_lifecycle as task_replay
import cli_task_lifecycle as cli_replay
import projection_format as oracle
from capture_projection import read_literal_projection

MARKERS = {
    'sqlite': 'cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de',
    'postgres': '448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208',
}
FORMAT = 'unicode17-ecmascript-literal-v1'
TEXT = 'F14 root · actual HTTP %_  '
LOWER = 'f14 root · actual http %_  '

def fixture(name):
    spec = importlib.util.spec_from_file_location('synthetic_' + name, HERE / (name + '.py'))
    out = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(out)
    return out.fixture

def material(rows):
    return next(row['observation'] for row in rows
                if row['kind'] == 'durableReadback' and row['observation']['searchProjection'])

def migrated(state, db):
    state = copy.deepcopy(state)
    state['migrations'].append([8, db, MARKERS[db]])
    messages = {m['id']: m['text'] for m in state['messages']}
    state['searchProjection'] = [
        {k: row[k] for k in ('message', 'channel', 'updatedMs')} |
        {'projectionFormat': FORMAT, 'textLower': messages[row['message']].lower(), 'mentionCount': 0}
        for row in state['searchProjection']
    ]
    return state

class ProjectionVariant(unittest.TestCase):
    def test_exact_marker(self):
        for db in MARKERS:
            self.assertFalse(oracle.literal_variant([[1, db, 'f'*64]], db))
            self.assertTrue(oracle.literal_variant([[8, db, MARKERS[db]]], db))
            self.assertTrue(oracle.literal_variant([[8, db, MARKERS[db]], [9, db, 'a'*64]], db))
            for invalid in (
                [[9, db, 'a'*64]], [[8, db, 'a'*64]],
                [[8, db, MARKERS[db]], [8, db, MARKERS[db]]],
                [[8, db, MARKERS['postgres' if db == 'sqlite' else 'sqlite']]],
            ):
                with self.assertRaises(ValueError):
                    oracle.literal_variant(invalid, db)

    def test_literal_not_tokenized(self):
        row = {'message': 1, 'channel': 2, 'projectionFormat': FORMAT,
               'textLower': LOWER, 'updatedMs': 10, 'mentionCount': 0}
        self.assertEqual(oracle.selected_literal_fold(TEXT), LOWER)
        self.assertTrue(oracle.literal_row_matches(row, TEXT))
        for changed in (
            {'textLower': TEXT}, {'textLower': LOWER.replace('%_', '')},
            {'textLower': LOWER.rstrip()}, {'projectionFormat': 'legacy'},
            {'mentionCount': True}, {'mentionCount': 1}, {'terms': 't663134'},
        ):
            self.assertFalse(oracle.literal_row_matches(row | changed, TEXT))
        for text in ('\x00', '@nickname', 'Å', 'İ', 'Σ', 'x'*4097):
            with self.assertRaises(ValueError):
                oracle.selected_literal_fold(text)

    def test_actual_sql_observer_reads_not_reconstructs(self):
        # Disposable authored row schema and synthetic content. No native service.
        with sqlite3.connect(':memory:') as db:
            db.executescript('''CREATE TABLE schema_migrations(version INTEGER,driver TEXT,checksum TEXT);
            CREATE TABLE search_documents(workspace_id TEXT,message_id TEXT,channel_id TEXT,text_lower TEXT,updated_ms INTEGER);
            CREATE TABLE search_mentions(workspace_id TEXT,message_id TEXT,term TEXT,exact INTEGER);''')
            db.execute('INSERT INTO schema_migrations VALUES(8,?,?)', ('sqlite', MARKERS['sqlite']))
            db.execute('INSERT INTO search_documents VALUES(?,?,?,?,?)', ('ws', 'id', 'ch', LOWER, 10))
            db.execute('INSERT INTO search_documents VALUES(?,?,?,?,?)', ('other', 'id', 'ch', 'unrelated', 10))
            db.execute('INSERT INTO search_mentions VALUES(?,?,?,?)', ('other', 'id', 'other', 0))
            db.execute('PRAGMA query_only=ON')
            sym = lambda kind, raw: {'id': 1, 'ch': 2}[raw]
            self.assertEqual(read_literal_projection(db.execute, 'ws', sym, 'sqlite'), [{
                'message': 1, 'channel': 2, 'projectionFormat': FORMAT, 'textLower': LOWER,
                'updatedMs': 10, 'mentionCount': 0,
            }])
            with self.assertRaises(AssertionError):
                read_literal_projection(db.execute, 'ws', sym, 'postgres')
            db.execute('PRAGMA query_only=OFF')
            db.execute('INSERT INTO search_mentions VALUES(?,?,?,?)', ('ws', 'id', 'synthetic', 0))
            self.assertEqual(read_literal_projection(db.execute, 'ws', sym, 'sqlite')[0]['mentionCount'], 1)
            db.execute('INSERT INTO search_mentions VALUES(?,?,?,?)', ('ws', 'orphan', 'synthetic', 0))
            with self.assertRaises(AssertionError):
                read_literal_projection(db.execute, 'ws', sym, 'sqlite')

    def test_each_strict_snapshot_preserves_legacy_and_v8(self):
        for db in MARKERS:
            browser = material(fixture('browser')(db))
            task = material(fixture('task_lifecycle')(db))
            mcp = material(fixture('mcp_roundtrip')(db))
            cli = material(fixture('cli_task')(db))
            for name, old, validate in (
                ('browser', browser, lambda s: browser_replay.snapshot(
                    s, s['channels'][0], s['authEpoch'], {1: 'F14 root · actual Chromium'}, backend=db)),
                ('task', task, lambda s: task_replay.readback(
                    s, db, s['authEpoch'], s['channels'][0])),
                ('mcp', mcp, lambda s: mcp_replay.snapshot(
                    s, db, s['authEpoch'], s['channels'][0], {5: 'F14 MCP root'})),
                ('cli', cli, lambda s: cli_replay.readback(
                    s, db, s['authEpoch'], s['channels'][0])),
            ):
                with self.subTest(backend=db, checker=name):
                    new = migrated(old, db)
                    self.assertEqual(validate(old), validate(new))
                    for invalid in (
                        old | {'migrations': new['migrations']},
                        new | {'migrations': old['migrations']},
                    ):
                        with self.assertRaises(browser_replay.Rejected):
                            validate(invalid)
                    for changes in ({'textLower': 'wrong'}, {'mentionCount': 1},
                                    {'updatedMs': -1}, {'projectionFormat': 'wrong'}):
                        invalid = copy.deepcopy(new)
                        invalid['searchProjection'][0].update(changes)
                        with self.assertRaises(browser_replay.Rejected):
                            validate(invalid)

if __name__ == '__main__':
    unittest.main(verbosity=2)
