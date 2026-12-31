"""Check the frozen upstream inventory and Plasma wire fixtures."""
import json
from pathlib import Path
import re
import unittest

HERE = Path(__file__).resolve().parent
INVENTORY = json.loads((HERE / "../../src/contracts/domain/routes.v1.json").read_text())
FIXTURE = json.loads((HERE / "fixtures.json").read_text())
UPSTREAM = json.loads((HERE / "upstream-conformance-index.json").read_text())


class ContractTest(unittest.TestCase):
    def test_upstream_pin(self):
        pin = INVENTORY["upstream"]["commit"]
        self.assertRegex(pin, r"^[a-f0-9]{40}$")
        self.assertEqual(pin, FIXTURE["upstreamCommit"])
        self.assertEqual(pin, UPSTREAM["commit"])
        self.assertEqual(INVENTORY["contract"], FIXTURE["contract"])

    def test_inventory(self):
        routes = INVENTORY["routes"]
        self.assertEqual(len(routes), 84)
        self.assertEqual(len({(r["method"], r["path"]) for r in routes}), 84)
        ids = {r["id"] for r in routes}
        self.assertEqual(len(ids), 84)
        self.assertEqual(sum(r["target"] == "v1_candidate" for r in routes), 44)
        self.assertTrue(all(r["status"] == "unimplemented" for r in routes))
        cases = FIXTURE["cases"]
        self.assertTrue(all(case["route"] in ids for case in cases))
        self.assertEqual(len({case["id"] for case in cases}), len(cases))

    def test_acceptance_coverage(self):
        checks = UPSTREAM["checks"]
        self.assertEqual(len(checks), 138)
        self.assertTrue(all(c["status"] == "not_run" for c in checks))
        self.assertLessEqual({"core", "paging", "search", "tasks", "inbox", "attachments"}, {c["group"] for c in checks})

    def test_channel_paths(self):
        path = re.compile(r"[a-z0-9][a-z0-9_-]*(?:/[a-z0-9][a-z0-9_-]*)*")
        for value in FIXTURE["channelPaths"]["valid"]:
            self.assertIsNotNone(path.fullmatch(value), value)
        for value in FIXTURE["channelPaths"]["invalid"]:
            self.assertIsNone(path.fullmatch(value), value)

    def test_thread_wire_fields(self):
        messages = FIXTURE["messages"]
        root, reply, nested, tombstone = (messages[key] for key in ("root", "reply", "nested", "tombstone"))
        self.assertIsNone(root["re"])
        self.assertIsNone(root["replyTo"])
        self.assertEqual(reply["re"], root["id"])
        self.assertIsNone(reply["replyTo"])
        self.assertEqual(nested["re"], root["id"])
        self.assertEqual(nested["replyTo"], reply["id"])
        self.assertEqual(nested["thread"], root["thread"])
        self.assertNotEqual(root["id"], root["thread"])
        self.assertEqual(tombstone["id"], reply["id"])
        self.assertEqual(tombstone["labels"], {})
        self.assertEqual(tombstone["attachments"], [])

    def test_task_transitions(self):
        states = {"absent", "waiting", "ready", "claimed", "blocked", "completed", "failed", "canceled"}
        from_claim = {"complete", "fail", "renew", "release", "expire"}
        for operation, before, after in FIXTURE["transitions"]:
            self.assertTrue(operation)
            self.assertIn(before, states)
            self.assertIn(after, states)
            self.assertNotIn(before, {"completed", "canceled"})
            if operation in from_claim:
                self.assertEqual(before, "claimed")
        self.assertEqual(FIXTURE["errors"]["claim_lost"], 409)
        self.assertEqual(FIXTURE["errors"]["invalid_needs"], 400)


if __name__ == "__main__":
    unittest.main()
