#!/usr/bin/env python3
"""Readiness regression: deterministic startup/denial cases and real PG 18.7.
No native build, external database, user records or credential output.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import sys
import threading
import unittest
from unittest import mock

import psycopg
import fixture

PG_NATIVE=None
CFG=dict(host="plasma.test",hostaddr="127.0.0.1",port=54441,database="postgres",
         user="d2fixture",password="synthetic",ca="/fixture/ca.crt")
STARTUP='connection failed: connection to server at "127.0.0.1", port 54441 failed: FATAL:  the database system is starting up'
REFUSED='connection failed: connection to server at "127.0.0.1", port 54441 failed: Connection refused'

class Process:
    def poll(self):
        return None

class Clock:
    def __init__(self):self.now=0.0
    def monotonic(self):return self.now
    def sleep(self,sec):self.now+=sec

class UnitReadiness(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name).resolve()
        self.row=(180007,str(self.data),CFG["user"],CFG["database"],True,True,False)
        self.clock=Clock()
        self.enterContext(mock.patch.object(fixture.time,"monotonic",self.clock.monotonic))
        self.enterContext(mock.patch.object(fixture.time,"sleep",self.clock.sleep))
    def connection(self,row=None,error=None):
        db=mock.MagicMock()
        db.__enter__.return_value=db
        if error is not None:db.execute.side_effect=error
        else:db.execute.return_value.fetchone.return_value=self.row if row is None else row
        return db
    def test_exact_startup_and_refusal_then_authenticated_query(self):
        db=self.connection()
        with mock.patch.object(psycopg,"connect",side_effect=[psycopg.OperationalError(REFUSED),psycopg.OperationalError(STARTUP),db]) as connect:
            fixture._wait_ready(Process(),CFG,self.data)
        self.assertEqual(connect.call_count,3)
        for call in connect.call_args_list:
            self.assertEqual(call.kwargs["sslmode"],"verify-full")
            self.assertEqual(call.kwargs["channel_binding"],"require")
            self.assertEqual(call.kwargs["gssencmode"],"disable")
            self.assertEqual(call.kwargs["sslrootcert"],CFG["ca"])
            self.assertEqual(call.kwargs["hostaddr"],"127.0.0.1")
        db.execute.assert_called_once()
        self.assertAlmostEqual(self.clock.now,0.2)
    def test_permanent_auth_tls_protocol_timeout_shutdown_not_retried(self):
        for message in (
            "FATAL:  password authentication failed for user",
            "SSL error: certificate verify failed",
            "server does not support SSL",
            "timeout expired",
            "FATAL:  the database system is shutting down",
            "invalid response to SSL negotiation",
            "connection reset by peer",
        ):
            with self.subTest(message=message):
                with mock.patch.object(psycopg,"connect",side_effect=psycopg.OperationalError(message)) as c:
                    with self.assertRaisesRegex(RuntimeError,"authenticated readiness rejected"):fixture._wait_ready(Process(),CFG,self.data)
                self.assertEqual(c.call_count,1)
    def test_retry_deadline_and_child_exit(self):
        with mock.patch.object(psycopg,"connect",side_effect=psycopg.OperationalError(STARTUP)) as c:
            with self.assertRaisesRegex(RuntimeError,"readiness timeout"):fixture._wait_ready(Process(),CFG,self.data,timeout=0.25)
        self.assertEqual(c.call_count,3)
        self.assertAlmostEqual(self.clock.now,0.25)
        srv=mock.Mock();srv.poll.side_effect=[None,1]
        with mock.patch.object(psycopg,"connect",side_effect=psycopg.OperationalError(REFUSED)) as c:
            with self.assertRaisesRegex(RuntimeError,"failed startup"):fixture._wait_ready(srv,CFG,self.data)
        self.assertEqual(c.call_count,1)
    def test_exact_identity_query_failure_and_child_exit_after_probe(self):
        for row in ((180006,*self.row[1:]),(self.row[0],"/wrong/data",*self.row[2:]),
                    (*self.row[:4],False,*self.row[5:]),(*self.row[:5],False,self.row[6]),
                    (*self.row[:6],True)):
            with mock.patch.object(psycopg,"connect",return_value=self.connection(row)) as c:
                with self.assertRaisesRegex(RuntimeError,"readiness identity mismatch"):fixture._wait_ready(Process(),CFG,self.data)
            self.assertEqual(c.call_count,1)
        with mock.patch.object(psycopg,"connect",return_value=self.connection(error=psycopg.errors.QueryCanceled("fixture"))) as c:
            with self.assertRaisesRegex(RuntimeError,"readiness query failed"):fixture._wait_ready(Process(),CFG,self.data)
        self.assertEqual(c.call_count,1)
        srv=mock.Mock();srv.poll.side_effect=[None,1]
        with mock.patch.object(psycopg,"connect",return_value=self.connection()) as c:
            with self.assertRaisesRegex(RuntimeError,"failed startup"):fixture._wait_ready(srv,CFG,self.data)
        self.assertEqual(c.call_count,1)
    def test_sqlstate_not_startup_cannot_be_retried(self):
        error=psycopg.errors.InvalidPassword(REFUSED)
        self.assertFalse(fixture._retryable_startup(error))
        error=psycopg.errors.ProtocolViolation(STARTUP)
        self.assertFalse(fixture._retryable_startup(error))

class RealReadiness(unittest.TestCase):
    def test_fresh_parallel_clusters_immediately_ready(self):
        # Real cluster() calls, no fake native DB; immediate second connection
        # uses the same TLS/SCRAM settings that callers use. Multiple fresh
        # startup processes amplify the original bare-TCP race without
        # injecting a production time/fault hook.
        counts={'connectionRefused':0,'startup':0};guard=threading.Lock();classify=fixture._retryable_startup
        def observed(error):
            result=classify(error)
            if result:
                with guard:counts['connectionRefused' if 'Connection refused' in str(error) else 'startup']+=1
            return result
        def one(_):
            with fixture.cluster(PG_NATIVE) as (c,data):
                with psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],
                    user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],
                    channel_binding="require",connect_timeout=3,autocommit=True) as db:
                    row=db.execute("SELECT current_setting('server_version_num')::int,current_setting('data_directory'),current_user,(SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()),(SELECT rolpassword LIKE 'SCRAM-SHA-256$%' FROM pg_authid WHERE rolname=current_user),pg_is_in_recovery()").fetchone()
                    self.assertEqual((row[0],Path(row[1]).resolve(),*row[2:]),(180007,data.resolve(),"d2fixture",True,True,False))
                return True
        with mock.patch.object(fixture,"_retryable_startup",side_effect=observed):
            with ThreadPoolExecutor(max_workers=3) as pool:
                self.assertEqual(list(pool.map(one,range(9))),[True]*9)
        print(f"actual fresh PG18.7 TLS/SCRAM clusters=9 refused={counts['connectionRefused']} startup={counts['startup']}",flush=True)
    def test_real_wrong_host_and_password_rejected_once(self):
        with fixture.cluster(PG_NATIVE) as (c,data):
            for bad in (dict(c,host="wrong.invalid"),dict(c,password="not-the-generated-password")):
                with mock.patch.object(psycopg,"connect",wraps=psycopg.connect) as connect:
                    with self.assertRaisesRegex(RuntimeError,"authenticated readiness rejected"):fixture._wait_ready(Process(),bad,data)
                self.assertEqual(connect.call_count,1)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pg-native",type=Path,required=True)
    a=p.parse_args();PG_NATIVE=a.pg_native.resolve()
    suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(UnitReadiness),
                             unittest.defaultTestLoader.loadTestsFromTestCase(RealReadiness)])
    sys.exit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
