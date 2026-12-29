"""Small deterministic harness checks, not product performance evidence."""
import importlib.util
import pathlib
import unittest
import http.server
import threading
import socketserver

spec=importlib.util.spec_from_file_location("board_perf",pathlib.Path(__file__).with_name("bench.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Harness(unittest.TestCase):
    def test_nearest_rank_and_empty(self):
        self.assertEqual(m.distribution([]),dict.fromkeys(("n","min","p50","p95","p99","max"),None)|{"n":0})
        self.assertEqual(m.distribution([1,2,3,4,5])["p50"],3)
        self.assertEqual(m.distribution([1,2,3,4,5])["p99"],5)
    def test_exact_attempt_count_and_classified_errors(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_GET(self):
                status=200 if self.path=="/ok" else 503
                self.send_response(status);self.end_headers();self.wfile.write(b"x")
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def spec(i):return "GET","/ok" if i%2==0 else "/fail",None,{},lambda s,b:s==200 and b==b"x"
        metrics,_,_=m.execute(server.server_port,spec,20,2,2)
        self.assertEqual(metrics["attempts"],20)
        self.assertEqual(metrics["successes"],10)
        self.assertEqual(metrics["errors"],{"unexpected_http_503":10})
        self.assertEqual(metrics["success_latency_ms"]["n"],10)
        self.assertEqual(metrics["all_attempt_latency_ms"]["n"],20)

if __name__=="__main__":unittest.main(verbosity=2)
