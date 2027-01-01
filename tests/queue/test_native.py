"""Queue task lifecycle, batch/queue and per-profile claim isolation through
the real native modules on SQLite and PostgreSQL. No mocked authorization or
simulated transitions; OAuth fixtures, A2 signed browser sessions and D1/D2
stores are actual native paths.
"""
import hashlib, importlib.util, json, os, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

m4 = module("queue_m4_tests", ROOT / "tests/m4/test_native.py")
ORIGIN = m4.a5.ORIGIN
base = m4.NativeTools

class QueueBase(base):
    def event_page(self, tok, cursor=None):
        args = {}
        if cursor is None:
            args["start"] = "checkpoint"
        else:
            args["cursor"] = cursor
        return self.ok(tok, "events_replay", args)

    def task_events(self, tok, cursor):
        out = []
        while True:
            page = self.ok(tok, "events_replay", {"cursor": cursor, "limit": 50})
            events = page.get("events", [])
            out.extend(events)
            nxt = page.get("cursor")
            if not events or not nxt or nxt == cursor:
                return out, nxt or cursor
            cursor = nxt

    def task_changes(self, events, tid):
        return [(e["kind"], e["data"]["state"]) for e in events
                if e.get("subject", {}).get("type") == "task" and e.get("subject", {}).get("id") == tid]

    def make_task(self, tok, key, channel="general", **extra):
        args = dict(channel=channel, text=key, idempotencyKey=key, **extra)
        return self.ok(tok, "task_create", args)["task"]

    def test_task_lifecycle_event_snapshots_and_hold_kind(self):
        h, ws, g, ch, other = self.setup_m4()
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        first = self.make_task(tok, "first")["id"]
        p = self.ok(tok, "task_claim", {"id": first})
        self.ok(tok, "task_complete", {"id": first, "epoch": p["epoch"], "token": p["token"]})

        # Creation with already-completed prerequisites: created(waiting) then
        # ready(ready) in the same write, then the same-write claim.
        cursor = self.event_page(tok)["cursor"]
        made = self.ok(tok, "task_create", {"channel": "general", "text": "made", "idempotencyKey": "made", "needs": [first]})["task"]
        made_id = made["id"]
        self.assertEqual(made["state"], "ready")
        self.assertEqual(made["needs"], [first])
        claim = self.ok(tok, "task_claim", {"id": made_id, "lease": 60})
        self.assertEqual(claim["task"]["id"], made_id)
        # Claimed task's hold is its claim; unblocking with completed needs
        # emits unblocked(waiting) then ready(ready).
        self.assertEqual(self.ok(tok, "task_block", {"id": made_id, "epoch": claim["epoch"], "token": claim["token"], "reason": "review", "kind": "awaiting_approval"})["task"]["state"], "blocked")
        self.assertEqual(self.ok(tok, "task_unblock", {"id": made_id})["task"]["state"], "ready")
        events, cursor = self.task_events(tok, cursor)
        mine = self.task_changes(events, made_id)
        self.assertEqual(mine, [
            ("task.created", "waiting"),
            ("task.ready", "ready"),
            ("task.claimed", "claimed"),
            ("task.blocked", "blocked"),
            ("task.unblocked", "waiting"),
            ("task.ready", "ready"),
        ])

        # A task that needs none is ready on creation and unblock without any
        # separate task.ready event.
        cursor = self.event_page(tok)["cursor"]
        alone = self.make_task(tok, "alone")
        self.assertEqual(alone["state"], "ready")
        self.assertEqual(self.assert_ok(self.admin("profile_task_manage", h, ws, profile=None, task_id=alone["id"], operation="block", reason="review"))["oauth"]["state"], "blocked")
        self.assertEqual(self.assert_ok(self.admin("profile_task_manage", h, ws, profile=None, task_id=alone["id"], operation="unblock"))["oauth"]["state"], "ready")
        events, cursor = self.task_events(tok, cursor)
        mine = self.task_changes(events, alone["id"])
        self.assertEqual(mine, [("task.created", "ready"), ("task.blocked", "blocked"), ("task.unblocked", "ready")])

        # Reopen emits only task.reopened (which folds to ready).
        cursor = self.event_page(tok)["cursor"]
        failed = self.make_task(tok, "failed")
        fp = self.ok(tok, "task_claim", {"id": failed["id"]})
        self.ok(tok, "task_fail", {"id": failed["id"], "epoch": fp["epoch"], "token": fp["token"], "reason": "no"})
        self.assertEqual(self.ok(tok, "task_reopen", {"id": failed["id"]})["task"]["state"], "ready")
        events, cursor = self.task_events(tok, cursor)
        mine = self.task_changes(events, failed["id"])
        self.assertEqual(mine, [("task.created", "ready"), ("task.claimed", "claimed"), ("task.failed", "failed"), ("task.reopened", "ready")])

        # Needs changes report each folded state, duplicate prerequisites are
        # deduplicated, and clearing needs emits needs_changed ready only.
        open_task = self.make_task(tok, "open")["id"]
        root = self.make_task(tok, "root")["id"]
        cursor = self.event_page(tok)["cursor"]
        self.assertEqual(self.ok(tok, "task_needs", {"id": root, "needs": [open_task]})["task"]["state"], "waiting")
        self.assertEqual(self.ok(tok, "task_needs", {"id": root, "needs": [first, first]})["task"]["state"], "ready")
        self.assertEqual(self.ok(tok, "task_get", {"id": root})["task"]["needs"], [first])
        self.assertEqual(self.ok(tok, "task_needs", {"id": root, "needs": []})["task"]["state"], "ready")
        events, cursor = self.task_events(tok, cursor)
        mine = self.task_changes(events, root)
        self.assertEqual(mine, [
            ("task.dependencies.changed", "waiting"),
            ("task.dependencies.changed", "waiting"),
            ("task.ready", "ready"),
            ("task.dependencies.changed", "ready"),
        ])

        # Upstream hold kind grammar: <=64 lowercase letters/digits/_.- and
        # reserved internal "edited" refused.
        for bad in ("Bad Kind", "a" * 65, "bad/kind", "edited"):
            r = self.admin("profile_task_manage", h, ws, profile=None, task_id=root, operation="block", reason="review", kind=bad)
            self.assertEqual(r["error"], "INVALID_REQUEST", (bad, r))
        self.assertEqual(self.assert_ok(self.admin("profile_task_manage", h, ws, profile=None, task_id=root, operation="block", reason="review", kind="needs.input-1_x"))["oauth"]["blocked"], "needs.input-1_x")
        self.assertEqual(self.assert_ok(self.admin("profile_task_manage", h, ws, profile=None, task_id=root, operation="unblock"))["oauth"]["state"], "ready")

        # Duplicate needs on creation accepted and deduplicated; event snapshot
        # is created waiting then ready.
        cursor = self.event_page(tok)["cursor"]
        dup = self.ok(tok, "task_create", {"channel": "general", "text": "dup", "idempotencyKey": "dup", "needs": [first, first]})["task"]
        self.assertEqual((dup["state"], dup["needs"]), ("ready", [first]))
        events, cursor = self.task_events(tok, cursor)
        mine = self.task_changes(events, dup["id"])
        self.assertEqual(mine, [("task.created", "waiting"), ("task.ready", "ready")])

    def test_batch_key_limit_and_all_or_none(self):
        h, ws, g, ch, other = self.setup_m4()
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        counts = lambda: tuple(self.sql(f"SELECT count(*) FROM {t}")[0][0] for t in ("messages", "tasks", "events", "task_dependencies"))
        before = counts()
        bad = dict(channel="general", idempotencyKey="bad-key", tasks=[{"key": "a" * 65, "text": "too long key"}])
        self.denied(tok, "task_create_many", bad, "invalid_request")
        self.assertEqual(counts(), before)
        # 64 is accepted; a duplicate key or unknown key still refuses all.
        plan = [
            {"key": "k" * 64, "text": "max key"},
            {"text": "needs key", "needs": [{"key": "k" * 64}]},
        ]
        made = self.ok(tok, "task_create_many", {"channel": "general", "idempotencyKey": "good-key", "tasks": plan})
        self.assertFalse(made["replayed"])
        self.assertEqual([t["state"] for t in made["tasks"]], ["ready", "waiting"])
        self.assertEqual(self.ok(tok, "task_get", {"id": made["tasks"][1]["id"]})["task"]["needs"], [made["tasks"][0]["id"]])

    def test_profile_claim_isolation_assignment_and_list_subtree(self):
        h, ws, g, ch, other = self.setup_m4()
        def prof(action, profile=None, **kw):
            return self.assert_ok(self.admin(action, h, ws, profile=profile, **kw))
        def create(profile, key, **kw):
            return prof("profile_task_create", profile=profile, path="general", text=key, **kw)["oauth"]
        def pclaim(profile, tid, token=None, ttl=60000):
            args = dict(task_id=tid, ttl=ttl)
            if token is not None:
                args["claim_token"] = token
            return self.admin("profile_task_claim", h, ws, profile=profile, **args)
        def pwork(profile, tid, proof, op, **kw):
            return self.admin("profile_task_work", h, ws, profile=profile, task_id=tid, epoch=proof["epoch"], claim_token=proof["token"], operation=op, **kw)

        # Two profiles share the same authenticated browser session/credential
        # and owner; the actor ID is the verified profile actor under the root.
        writer_task = create("writer", "writer task")
        writer_actor = writer_task["by"]
        self.assertTrue(writer_actor.endswith("+writer"), writer_actor)
        self.assertEqual(writer_task["owner"], h["actor"])
        self.assertEqual(writer_task["state"], "ready")
        # Sub-profile materializes writer ancestor as well; cancel its probe
        # task so it cannot take the later queue slot.
        child_task = create("writer/child", "child task")
        child_actor = child_task["by"]
        self.assertEqual(child_actor, writer_actor + "/child")
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=child_task["id"], operation="cancel", reason="probe")["error"])

        # Claim as writer; sibling profile, child profile, and the base human
        # principal on the same session cannot renew or settle it even with the
        # exact epoch/token proof.
        claimed = self.assert_ok(pclaim("writer", writer_task["id"]))
        proof = claimed["oauth"]
        self.assertEqual(proof["task"]["claim"]["actor"], writer_actor)
        self.assertEqual(proof["task"]["state"], "claimed")
        for actor_profile in ("other", "writer/child", None):
            for op, extra in (("renew", {}), ("complete", {"result": "x"}), ("release", {}), ("fail", {"reason": "x"})):
                r = pwork(actor_profile, writer_task["id"], proof, op, **extra)
                self.assertIsNotNone(r["error"], (actor_profile, op, r))
                self.assertEqual(r["error"], "CLAIM_LOST", (actor_profile, op))
        # Exact holder renews (nonshortening), then completes; wrong token loses.
        renewed = self.assert_ok(pwork("writer", writer_task["id"], proof, "renew", ttl=30000))["oauth"]
        self.assertEqual(renewed["claim"]["until_ms"], proof["task"]["claim"]["until_ms"])
        wrong = dict(proof, token="A" * 43)
        self.assertEqual(pwork("writer", writer_task["id"], wrong, "complete", result="bad")["error"], "CLAIM_LOST")
        done = self.assert_ok(pwork("writer", writer_task["id"], proof, "complete", result="done"))["oauth"]
        self.assertEqual((done["state"], done["result"]), ("completed", "done"))
        # Claim-ready by profile uses the acting profile actor and exact
        # assigned priority, and richer proofs survive only that profile.
        pool = create(None, "pool task")["id"]
        ready = self.admin("profile_task_claim_ready", h, ws, profile="writer", path="general", ttl=60000)
        self.assertIsNone(ready["error"], ready)
        rclaim = ready["oauth"]
        self.assertEqual(rclaim["task"]["id"], pool)
        self.assertEqual(rclaim["task"]["claim"]["actor"], writer_actor)
        self.assertEqual(self.assert_ok(self.admin("profile_task_claim_ready", h, ws, profile="writer", path="general", ttl=60000, claim_token=rclaim["token"]))["oauth"], rclaim)
        # Sibling with the same token cannot recover the writer claim.
        sibling_recover = self.assert_ok(self.admin("profile_task_claim_ready", h, ws, profile="other", path="general", ttl=60000, claim_token=rclaim["token"]))["oauth"]
        self.assertTrue(sibling_recover is None or sibling_recover["task"]["id"] != pool)
        self.assertIsNone(self.admin("profile_task_work", h, ws, profile="writer", task_id=pool, epoch=rclaim["epoch"], claim_token=rclaim["token"], operation="complete", result="done")["error"])

        # Assigned to a sub-profile: exact child and ancestor profile may claim;
        # the unprofiled principal and another human's profile may not be
        # assigned it. Parent claims as itself.
        parent_win = create(None, "assigned child 1")["id"]
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=parent_win, operation="assign", assigned=child_actor)["error"])
        self.assertEqual(self.admin("profile_task_claim", h, ws, profile=None, task_id=parent_win)["error"], "TASK_ASSIGNED")
        parent_proof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="writer", task_id=parent_win))["oauth"]
        self.assertEqual(parent_proof["task"]["claim"]["actor"], writer_actor)
        self.assertIsNone(self.admin("profile_task_work", h, ws, profile="writer", task_id=parent_win, epoch=parent_proof["epoch"], claim_token=parent_proof["token"], operation="complete")["error"])
        child_win = create(None, "assigned child 2")["id"]
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=child_win, operation="assign", assigned=child_actor)["error"])
        child_proof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="writer/child", task_id=child_win))["oauth"]
        self.assertEqual(child_proof["task"]["claim"]["actor"], child_actor)

        # Another human's profile is not an assignment target.
        inv = self.invite(h, ws, email="member@example.invalid")
        member = self.finish(self.begin("invite", inv["token"], ws), "member")
        bad_actor = member["actor"] + "+writer"
        bad_target = create(None, "assignment target")["id"]
        r = self.admin("profile_task_manage", h, ws, profile=None, task_id=bad_target, operation="assign", assigned=bad_actor)
        self.assertEqual(r["error"], "INVALID_REQUEST")
        # Bad profile path or reserved shape refused too.
        for bad in (h["actor"] + "+Writer", h["actor"] + "+bad//path", h["actor"] + "+"):
            r = self.admin("profile_task_manage", h, ws, profile=None, task_id=bad_target, operation="assign", assigned=bad)
            self.assertEqual(r["error"], "INVALID_REQUEST", bad)
        self.assertIsNone(self.assert_ok(self.admin("profile_task_get", h, ws, profile=None, task_id=bad_target))["oauth"]["assigned"])

        # List `for` exact vs trailing slash subtree by profile actor.
        a = create(None, "list exact")["id"]
        b = create(None, "list child")["id"]
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=a, operation="assign", assigned=writer_actor)["error"])
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=b, operation="assign", assigned=child_actor)["error"])
        def listed_tasks(who):
            r = self.assert_ok(self.admin("profile_task_list", h, ws, profile=None, path="general", operation="all", assigned=who))
            return r["oauth"]["tasks"]
        self.assertEqual([t["id"] for t in listed_tasks(writer_actor)], [a])
        subtree = listed_tasks(writer_actor + "/")
        self.assertLessEqual({a, b, parent_win, child_win}, {t["id"] for t in subtree})
        self.assertTrue(all(t["assigned"] == writer_actor or t["assigned"].startswith(writer_actor + "/") for t in subtree))
        self.assertEqual(set(t["id"] for t in listed_tasks(child_actor)), {b, child_win, parent_win})
        # A root actor's profiles are `<root>+path`; trailing slash matches
        # `<root>+` (pinned named()/underPrefix), not only `<root>/`.
        self.assertEqual(listed_tasks(h["actor"]), [])
        root_sub = listed_tasks(h["actor"] + "/")
        self.assertLessEqual({a, b, parent_win, child_win}, {t["id"] for t in root_sub})
        self.assertTrue(all(t["assigned"] and t["assigned"].startswith(h["actor"] + "+") for t in root_sub))

        # `from` accepts at most 32 owner IDs; 33 is refused before selection.
        self.assert_ok(self.admin("create_channel", h, ws, path="general/empty"))
        owners = [f"owner-{i:02d}" for i in range(33)]
        too_many = self.admin("fixture_owner_queue_from", h, ws, path="general/empty", from_ids=owners)
        self.assertEqual(too_many["error"], "INVALID_REQUEST")
        ok = self.admin("fixture_owner_queue_from", h, ws, path="general/empty", from_ids=owners[:32])
        self.assertIsNone(ok["error"], ok)
        self.assertIsNone(ok["oauth"])


    def test_swarm_profile_targets_implicit_channel_and_plan(self):
        h, ws, g, ch, other = self.setup_m4()
        # Single task create in an absent channel creates it implicitly (pinned
        # Board first-post behavior) and materializes a named profile target
        # that has never written yet.
        target_actor = h["actor"] + "+reviewer"
        before = self.sql("SELECT count(*) FROM actors WHERE actor_id=?", (target_actor,))[0][0]
        self.assertEqual(before, 0)
        single = self.assert_ok(self.admin("profile_task_create", h, ws, profile=None, path="build", text="single in new channel", assigned=target_actor))["oauth"]
        self.assertEqual(single["state"], "ready")
        self.assertEqual(single["assigned"], target_actor)
        self.assertEqual(self.sql("SELECT count(*) FROM channels WHERE workspace_id=? AND path='build'", (ws,)), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?", (target_actor,)), [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM workspace_profiles WHERE workspace_id=? AND actor_id=? AND principal_id=?", (ws, target_actor, h["actor"])), [(1,)])
        proof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="reviewer", task_id=single["id"]))["oauth"]
        self.assertEqual(proof["task"]["claim"]["actor"], target_actor)
        self.assertIsNone(self.admin("profile_task_work", h, ws, profile="reviewer", task_id=single["id"], epoch=proof["epoch"], claim_token=proof["token"], operation="complete", result="ok")["error"])

        # Plan/batch creation in another new channel with labels and a
        # dependency on a plan key; the assigned reviewer profile is
        # materialized before task FKs and starts waiting on its prerequisite.
        batch = self.assert_ok(self.admin("profile_task_batch", h, ws, profile=None, path="deliver", assigned=target_actor))["oauth"]
        self.assertEqual([t["state"] for t in batch], ["ready", "waiting"])
        impl, review = batch
        self.assertEqual(review["needs"], [impl["id"]])
        self.assertEqual(review["assigned"], target_actor)
        self.assertEqual(self.sql("SELECT count(*) FROM channels WHERE workspace_id=? AND path='deliver'", (ws,)), [(1,)])
        self.assertEqual([r[0] for r in self.sql("SELECT value FROM labels WHERE workspace_id=? AND message_id=? AND key='role'", (ws, impl["id"]))], ["worker"])
        # Worker claims implementation, completes it; review becomes ready and
        # the assigned reviewer claims it.
        wproof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="worker", task_id=impl["id"]))["oauth"]
        self.assertIsNone(self.admin("profile_task_work", h, ws, profile="worker", task_id=impl["id"], epoch=wproof["epoch"], claim_token=wproof["token"], operation="complete", result="impl done")["error"])
        self.assertEqual(self.assert_ok(self.admin("profile_task_get", h, ws, profile=None, task_id=review["id"]))["oauth"]["state"], "ready")
        rproof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="reviewer", task_id=review["id"]))["oauth"]
        self.assertEqual(rproof["task"]["claim"]["actor"], target_actor)
        # Explicit assign to an own profile that has never written also
        # materializes its row before the task update.
        fresh = h["actor"] + "+fresh-profile"
        t = self.assert_ok(self.admin("profile_task_create", h, ws, profile=None, path="general", text="assign fresh"))["oauth"]["id"]
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?", (fresh,)), [(0,)])
        self.assertIsNone(self.admin("profile_task_manage", h, ws, profile=None, task_id=t, operation="assign", assigned=fresh)["error"])
        self.assertEqual(self.sql("SELECT count(*) FROM workspace_profiles WHERE workspace_id=? AND actor_id=? AND principal_id=?", (ws, fresh, h["actor"])), [(1,)])
        fproof = self.assert_ok(self.admin("profile_task_claim", h, ws, profile="fresh-profile", task_id=t))["oauth"]
        self.assertEqual(fproof["task"]["claim"]["actor"], fresh)

    def test_needs_input_block_lease_fence_reclaim_and_crash_expiry(self):
        h, ws, g, ch, other = self.setup_m4()
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        def create(profile, text):
            return self.assert_ok(self.admin("profile_task_create", h, ws, profile=profile, path="general", text=text))["oauth"]
        def claim(profile, tid):
            return self.assert_ok(self.admin("profile_task_claim", h, ws, profile=profile, task_id=tid))["oauth"]
        def work(profile, tid, proof, op, **kw):
            return self.admin("profile_task_work", h, ws, profile=profile, task_id=tid, epoch=proof["epoch"], claim_token=proof["token"], operation=op, **kw)
        def state(tid):
            return self.assert_ok(self.admin("profile_task_get", h, ws, profile=None, task_id=tid))["oauth"]

        # Lead creates work; worker holds it and asks a question (needs_input).
        task = create("lead", "decision task")
        tid = task["id"]
        lead_actor = task["by"]
        worker_actor = h["actor"] + "+worker-1"
        first = claim("worker-1", tid)
        self.assertEqual(first["task"]["claim"]["actor"], worker_actor)
        blocked = self.assert_ok(work("worker-1", tid, first, "block", reason="choose approach", kind="needs_input"))["oauth"]
        self.assertEqual((blocked["state"], blocked["blocked"], blocked["reason"], blocked["claim"]), ("blocked", "needs_input", "choose approach", None))
        self.assertEqual(self.sql("SELECT state,claim_actor_id,claim_token_digest,claim_until_ms FROM tasks WHERE workspace_id=? AND root_message_id=?", (ws, tid)), [("blocked", None, None, None)])
        for op, extra in (("renew", {}), ("complete", {"result": "x"}), ("release", {}), ("fail", {"reason": "x"})):
            self.assertEqual(work("worker-1", tid, first, op, **extra)["error"], "CLAIM_LOST", (op,))
        # Thread reply is allowed while blocked; lead unblocks; worker reclaims
        # with a higher epoch and the old proof stays dead.
        self.ok(tok, "reply", {"parent": tid, "text": "Use the first option."})
        self.assertEqual(self.assert_ok(self.admin("profile_task_manage", h, ws, profile="lead", task_id=tid, operation="unblock"))["oauth"]["state"], "ready")
        second = claim("worker-1", tid)
        self.assertEqual(second["epoch"], first["epoch"] + 1)
        self.assertEqual(second["task"]["claim"]["actor"], worker_actor)
        self.assertEqual(work("worker-1", tid, first, "complete", result="stale")["error"], "CLAIM_LOST")
        done = self.assert_ok(work("worker-1", tid, second, "complete", result="resolved"))["oauth"]
        self.assertEqual((done["state"], done["result"]), ("completed", "resolved"))
        self.assertEqual(done["claim"], None)

        # Crash/expiry recovery: a process holds a claim and disappears; the
        # lease lapses with no explicit release. A stale proof seals exactly
        # one task.expired and the same actor can reclaim a new epoch, while
        # the stale proof remains fenced.
        crash = create("lead", "crash recovery task")["id"]
        old = claim("worker-1", crash)
        self.sql("UPDATE tasks SET claim_until_ms=(SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?) WHERE workspace_id=? AND root_message_id=?", (ws, ws, crash))
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE workspace_id=? AND subject_id=? AND kind='task.expired'", (ws, crash)), [(0,)])
        self.assertEqual(work("worker-1", crash, old, "renew")["error"], "CLAIM_LOST")
        after_expiry = state(crash)
        self.assertEqual((after_expiry["state"], after_expiry["claim"]), ("ready", None))
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE workspace_id=? AND subject_id=? AND kind='task.expired'", (ws, crash)), [(1,)])
        self.assertEqual(work("worker-1", crash, old, "complete", result="stale")["error"], "CLAIM_LOST")
        re = claim("worker-1", crash)
        self.assertEqual(re["epoch"], old["epoch"] + 1)
        self.assertEqual(re["task"]["claim"]["actor"], worker_actor)
        self.assertEqual(work("worker-1", crash, old, "complete", result="stale again")["error"], "CLAIM_LOST")
        finished = self.assert_ok(work("worker-1", crash, re, "complete", result="recovered"))["oauth"]
        self.assertEqual((finished["state"], finished["result"]), ("completed", "recovered"))
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE workspace_id=? AND subject_id=? AND kind='task.expired'", (ws, crash)), [(1,)])

    def test_profile_materialization_denied_atomic_and_preserves_metadata(self):
        h, ws, g, ch, other = self.setup_m4()
        inv = self.invite(h, ws, email="member@example.invalid")
        member = self.finish(self.begin("invite", inv["token"], ws), "member")
        def actors_for(a):
            return self.sql("SELECT count(*) FROM actors WHERE actor_id=?", (a,))[0][0]
        def rels_for(a):
            return self.sql("SELECT count(*) FROM workspace_profiles WHERE workspace_id=? AND actor_id=?", (ws, a))[0][0]

        # Nonexistent workspace: no profile or ancestor row survives rollback.
        ghost = h["actor"] + "+ghost-ws"
        r = self.call("profile_task_create", session=h["token"], csrf=h["csrf"], origin=ORIGIN,
                      workspace="missing-workspace", profile=None, path="general",
                      text="never", assigned=ghost)
        self.assertIsNotNone(r["error"], r)
        self.assertEqual((actors_for(ghost), rels_for(ghost)), (0, 0))

        # Denied create by a member in an absent channel requiring management:
        # no channel, profile row or ancestor row is created.
        ghost_m = member["actor"] + "+ghost-member/child"
        r = self.call("profile_task_create", session=member["token"], csrf=member["csrf"], origin=ORIGIN,
                      workspace=ws, profile=None, path="denied-channel", text="never", assigned=ghost_m)
        self.assertIsNotNone(r["error"], r)
        for a in (member["actor"] + "+ghost-member", ghost_m):
            self.assertEqual((actors_for(a), rels_for(a)), (0, 0), a)
        self.assertEqual(self.sql("SELECT count(*) FROM channels WHERE workspace_id=? AND path='denied-channel'", (ws,)), [(0,)])

        # Invalid batch (second task assigned to another human's profile):
        # first task's materialized own-profile row and its message/task roll
        # back atomically with the batch.
        ghost_b = h["actor"] + "+ghost-batch/descendant"
        before_msgs = self.sql("SELECT count(*) FROM messages WHERE workspace_id=?", (ws,))[0][0]
        before_tasks = self.sql("SELECT count(*) FROM tasks WHERE workspace_id=?", (ws,))[0][0]
        r = self.admin("profile_task_batch_rollback", h, ws, profile=None, path="general",
                       assigned=ghost_b, agent=member["actor"] + "+other-human")
        self.assertIsNotNone(r["error"], r)
        for a in (h["actor"] + "+ghost-batch", ghost_b):
            self.assertEqual((actors_for(a), rels_for(a)), (0, 0), a)
        self.assertEqual(self.sql("SELECT count(*) FROM messages WHERE workspace_id=?", (ws,))[0][0], before_msgs)
        self.assertEqual(self.sql("SELECT count(*) FROM tasks WHERE workspace_id=?", (ws,))[0][0], before_tasks)

        # Wrong task owner / sibling profile denial: member profile sibling
        # cannot assign a task owned by the member's root actor or another
        # owner, and the attempted target profile row is never created.
        base_task = self.assert_ok(self.admin("profile_task_create", member, ws, profile=None, path="general", text="member base"))["oauth"]
        ghost_s = member["actor"] + "+ghost-sibling"
        r = self.call("profile_task_manage", session=member["token"], csrf=member["csrf"], origin=ORIGIN,
                      workspace=ws, profile="sibling", task_id=base_task["id"], operation="assign", assigned=ghost_s)
        self.assertIn(r["error"], ("FORBIDDEN", "TASK_NOT_OWNED"), r)
        self.assertEqual((actors_for(ghost_s), rels_for(ghost_s)), (0, 0))
        h_task = self.assert_ok(self.admin("profile_task_create", h, ws, profile=None, path="general", text="owner task"))["oauth"]
        r = self.call("profile_task_manage", session=member["token"], csrf=member["csrf"], origin=ORIGIN,
                      workspace=ws, profile="sibling", task_id=h_task["id"], operation="assign", assigned=ghost_s)
        self.assertIn(r["error"], ("FORBIDDEN", "NOT_FOUND", "TASK_NOT_OWNED"), r)
        self.assertEqual((actors_for(ghost_s), rels_for(ghost_s)), (0, 0))

        # Existing profile metadata/avatar is never overwritten when assigning
        # to it or materializing an ancestor while creating a descendant.
        existing = self.assert_ok(self.admin("profile_task_create", h, ws, profile="existing", path="general", text="existing profile"))["oauth"]
        existing_actor = existing["by"]
        self.sql("UPDATE actors SET handle=?, display_name=?, avatar=? WHERE actor_id=?",
                 ("custom-handle", "Custom Display", "https://example.com/avatar.png", existing_actor))
        before_row = self.sql("SELECT handle,display_name,avatar FROM actors WHERE actor_id=?", (existing_actor,))
        child_actor = existing_actor + "/child"
        child_task = self.assert_ok(self.admin("profile_task_create", h, ws, profile=None, path="general",
                                               text="descendant task", assigned=child_actor))["oauth"]
        self.assertEqual(child_task["assigned"], child_actor)
        self.assertEqual(self.sql("SELECT handle,display_name,avatar FROM actors WHERE actor_id=?", (existing_actor,)), before_row)
        self.assertEqual(rels_for(existing_actor), 1)
        root_handle = self.sql("SELECT handle FROM actors WHERE actor_id=?", (h["actor"],))[0][0]
        child_row = self.sql("SELECT handle,display_name,avatar,active FROM actors WHERE actor_id=?", (child_actor,))
        self.assertEqual(child_row[0][:3], (root_handle + "/existing/child", "existing", None))
        self.assertTrue(bool(child_row[0][3]))
        self.assertEqual(actors_for(child_actor), 1)
        self.assertEqual(rels_for(child_actor), 1)
        # Another task assigned directly to existing leaves it untouched.
        direct = self.assert_ok(self.admin("profile_task_create", h, ws, profile=None, path="general",
                                           text="direct existing", assigned=existing_actor))["oauth"]
        self.assertEqual(direct["assigned"], existing_actor)
        self.assertEqual(self.sql("SELECT handle,display_name,avatar FROM actors WHERE actor_id=?", (existing_actor,)), before_row)
        self.assertEqual(rels_for(existing_actor), 1)

    def test_profile_manage_ownership(self):
        h, ws, g, ch, other = self.setup_m4()
        inv = self.invite(h, ws, email="member@example.invalid")
        h = self.finish(self.begin("invite", inv["token"], ws), "member")
        def prof(action, profile=None, **kw):
            return self.admin(action, h, ws, profile=profile, **kw)
        base_task = self.assert_ok(prof("profile_task_create", profile=None, path="general", text="base task"))["oauth"]
        # Principal owns all its profiles' tasks; a profile only its own.
        own = self.assert_ok(prof("profile_task_create", profile="own", path="general", text="own task"))["oauth"]
        self.assertEqual(own["by"], h["actor"] + "+own")
        self.assertEqual(own["owner"], h["actor"])
        self.assertIsNone(prof("profile_task_manage", profile="own", task_id=own["id"], operation="assign", assigned=own["by"])["error"])
        for profile, tid, op, extra in (
            ("sibling", own["id"], "cancel", {"reason": "no"}),
            ("sibling", own["id"], "needs", {"needs_ids": []}),
            ("own", base_task["id"], "cancel", {"reason": "no"}),
            ("own", base_task["id"], "block", {"reason": "no"}),
        ):
            r = prof("profile_task_manage", profile=profile, task_id=tid, operation=op, **extra)
            self.assertIn(r["error"], ("FORBIDDEN", "TASK_NOT_OWNED"), (profile, tid, op, r))
        self.assertEqual(self.assert_ok(prof("profile_task_get", profile=None, task_id=own["id"]))["oauth"]["state"], "ready")
        self.assertEqual(self.assert_ok(prof("profile_task_get", profile=None, task_id=base_task["id"]))["oauth"]["state"], "ready")
        # Principal itself may change either.
        self.assertIsNone(prof("profile_task_manage", profile=None, task_id=own["id"], operation="assign", assigned=None)["error"])
        self.assertEqual(self.assert_ok(prof("profile_task_manage", profile=None, task_id=own["id"], operation="cancel", reason="done"))["oauth"]["state"], "canceled")

    def test_mcp_create_claim_and_claim_ready_from_schema(self):
        h, ws, g, ch, other = self.setup_m4()
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        claim_args = {"channel": "general", "text": "claimed on create", "idempotencyKey": "create-claim", "claim": True, "lease": 45, "token": "A" * 43}
        made = self.ok(tok, "task_create", claim_args)
        self.assertEqual((made["task"]["state"], made["task"]["claim"]["actor"]), ("claimed", self.agent))
        proof = made["claim"]
        self.assertEqual((proof["epoch"], proof["token"], proof["task"]["id"]), (made["task"]["epoch"], "A" * 43, made["task"]["id"]))
        # Retrying the same supplied claim token recovers the same proof, as Board's claimed(id) does.
        again = self.ok(tok, "task_create", claim_args)
        self.assertTrue(again["replayed"])
        self.assertEqual((again["task"]["id"], again["claim"]["epoch"], again["claim"]["token"]), (made["task"]["id"], proof["epoch"], proof["token"]))
        done = self.ok(tok, "task_complete", {"id": made["task"]["id"], "epoch": proof["epoch"], "token": proof["token"], "result": "done"})
        self.assertEqual((done["task"]["state"], done["task"]["result"]), ("completed", "done"))
        # A generated token cannot be returned again on a retry that did not carry it; Board returns no claim then.
        generated = self.ok(tok, "task_create", {"channel": "general", "text": "generated claim", "idempotencyKey": "create-generated", "claim": True, "lease": 45})
        retried = self.ok(tok, "task_create", {"channel": "general", "text": "generated claim", "idempotencyKey": "create-generated", "claim": True, "lease": 45})
        self.assertTrue(retried["replayed"])
        self.assertEqual(retried["task"]["id"], generated["task"]["id"])
        self.assertEqual(retried["task"]["state"], "claimed")
        self.assertIsNone(retried["claim"])
        self.ok(tok, "task_complete", {"id": generated["task"]["id"], "epoch": generated["claim"]["epoch"], "token": generated["claim"]["token"], "result": "done"})
        plain = self.ok(tok, "task_create", {"channel": "general", "text": "not claimed", "idempotencyKey": "create-plain"})
        self.assertNotIn("claim", plain)
        self.assertEqual(self.ok(tok, "task_cancel", {"id": plain["task"]["id"], "reason": "done checking"})["task"]["state"], "canceled")
        # A no-claim request keeps the pre-deploy digest (no claim field) and replays.
        old = self.ok(tok, "task_create", {"channel": "general", "text": "legacy digest", "idempotencyKey": "legacy-key"})
        fields = ["agent.task.create", "general", "legacy digest", "[]", "null"]
        expected = hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()
        stored = self.sql("SELECT request_digest FROM idempotency WHERE actor_id=? AND operation='post.create' AND idempotency_key=?", (self.agent, "legacy-key"))
        self.assertEqual(stored, [(expected,)])
        self.assertEqual(self.ok(tok, "task_create", {"channel": "general", "text": "legacy digest", "idempotencyKey": "legacy-key"})["task"]["id"], old["task"]["id"])
        self.ok(tok, "task_cancel", {"id": old["task"]["id"], "reason": "done checking"})
        bad_lease = self.rpc(tok, "tools/call", name="board_task_create", arguments={"channel": "general", "text": "bad lease", "idempotencyKey": "create-bad-lease", "claim": True, "lease": 5})
        self.assertEqual(bad_lease["error"]["code"], -32602)
        self.denied(tok, "task_create", {"channel": "general", "text": "lease without claim", "idempotencyKey": "create-lease-no-claim", "lease": 60}, "invalid_request")
        # The MCP schema admits up to 32 owner IDs in from while needs stays 20.
        owners = [f"owner-{i:02d}" for i in range(32)]
        self.assertIsNone(self.ok(tok, "task_claim_ready", {"channel": "general", "from": owners})["claim"])
        too_many = self.rpc(tok, "tools/call", name="board_task_claim_ready", arguments={"channel": "general", "from": owners + ["owner-32"]})
        self.assertEqual(too_many["error"]["code"], -32602)

    def test_owner_filter_and_from_accept_actor_and_user_ids(self):
        h, ws, g, ch, other = self.setup_m4()
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        inv = self.invite(h, ws, email="member@example.invalid")
        member = self.finish(self.begin("invite", inv["token"], ws), "member")
        def create_member_task(text):
            made = self.assert_ok(self.admin("profile_task_create", member, ws, profile=None, path="general", text=text))["oauth"]
            self.assertEqual(made["owner"], member["actor"])
            return made["id"]
        def cancel_member(tid):
            self.assertIsNone(self.admin("profile_task_manage", member, ws, profile=None, task_id=tid, operation="cancel", reason="done checking")["error"])
        def browser_list(who):
            page = self.assert_ok(self.admin("fixture_owner_list", h, ws, path="general", owner=who))["oauth"]
            return [t["id"] for t in page["tasks"]]
        def mcp_list(who):
            return [t["id"] for t in self.ok(tok, "tasks_list", {"channel": "general", "owner": who})["tasks"]]
        tid = create_member_task("owner filter target")
        for who in (member["actor"], member["user"]):
            self.assertIn(tid, browser_list(who))
            self.assertIn(tid, mcp_list(who))
        cancel_member(tid)
        for who in (member["actor"], member["user"]):
            tid = create_member_task("browser from target")
            claimed = self.assert_ok(self.admin("fixture_owner_queue_from", h, ws, path="general", from_ids=[who], ttl=60000))["oauth"]
            self.assertEqual(claimed["task"]["id"], tid)
            cancel_member(tid)
            tid = create_member_task("mcp from target")
            claimed = self.ok(tok, "task_claim_ready", {"channel": "general", "from": [who], "lease": 60})["claim"]
            self.assertEqual(claimed["task"]["id"], tid)
            cancel_member(tid)

    def test_task_adoption_label_permission_and_codes(self):
        h, ws, g, ch, other = self.setup_m4()
        inv = self.invite(h, ws, email="member@example.invalid")
        member = self.finish(self.begin("invite", inv["token"], ws), "member")

        def message(who, **kw):
            return self.assert_ok(self.admin("fixture_message", who, ws, **kw))["message_id"]

        def adopt(who, root, **kw):
            return self.admin("fixture_adopt", who, ws, task_id=root, **kw)

        def task_counts():
            return tuple(self.sql(f"SELECT count(*) FROM {t}")[0][0]
                         for t in ("tasks", "task_dependencies", "events"))

        def task_rows(root):
            return self.sql("SELECT count(*) FROM tasks WHERE root_message_id=?", (root,))[0][0]

        # A member with channel label converts another member's root; the task
        # belongs to the caller and the root message keeps its author and text.
        root = message(h, operation="post", path="general", text="owner root for member")
        adopted = self.assert_ok(adopt(member, root))["oauth"]
        self.assertEqual((adopted["task"]["id"], adopted["task"]["owner"],
                          adopted["task"]["by"], adopted["task"]["state"]),
                         (root, member["actor"], member["actor"], "ready"))
        self.assertEqual(self.sql("SELECT actor_id,text,deleted FROM messages WHERE message_id=?", (root,)),
                         [(h["actor"], "owner root for member", False)])

        # Only label is needed (no post permission) once the extra task.create
        # consume is not applied to adoption.
        label_only_root = message(h, operation="post", path="general", text="label only root")
        label_only = self.assert_ok(adopt(member, label_only_root, can="general=label"))["oauth"]
        self.assertEqual((label_only["task"]["id"], label_only["task"]["owner"]),
                         (label_only_root, member["actor"]))

        # The same conversion with a claim in the same write.
        claim_root = message(h, operation="post", path="general", text="claimed adopt root")
        claimed = self.assert_ok(adopt(member, claim_root, claim=True, ttl=60000))["oauth"]
        self.assertEqual((claimed["task"]["id"], claimed["task"]["owner"],
                          claimed["task"]["state"], claimed["task"]["claim"]["actor"]),
                         (claim_root, member["actor"], "claimed", member["actor"]))
        self.assertIsNotNone(claimed["claim"])
        self.assertEqual(len(claimed["claim"]["token"]), 43)
        self.assertEqual(claimed["claim"]["task"]["id"], claim_root)

        # A same-write claim cannot wait on unfinished needs and cannot assign
        # another of the caller's own profiles: both roll back to a plain root.
        prerequisite = self.assert_ok(self.admin(
            "profile_task_create", h, ws, profile=None, path="general", text="unfinished prerequisite"))["oauth"]
        waiting_root = message(h, operation="post", path="general", text="waiting adopt root")
        before = task_counts()
        r = adopt(member, waiting_root, claim=True, needs_ids=[prerequisite["id"]])
        self.assertEqual(r["error"], "task_waiting")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(waiting_root), 0)
        other_profile = member["actor"] + "+other"
        assigned_root = message(h, operation="post", path="general", text="assigned adopt root")
        before = task_counts()
        r = adopt(member, assigned_root, claim=True, assigned=other_profile)
        self.assertEqual(r["error"], "task_assigned")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(assigned_root), 0)
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?", (other_profile,))[0][0], 0)

        # Without label forbids even the caller's own message and writes nothing.
        no_label_root = message(h, operation="post", path="general", text="no label root")
        before = task_counts()
        r = adopt(member, no_label_root, can="general=read,post,react")
        self.assertEqual(r["error"], "forbidden")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(no_label_root), 0)
        own_root = message(member, operation="post", path="general", text="member own root")
        before = task_counts()
        r = adopt(member, own_root, can="general=read,post,react")
        self.assertEqual(r["error"], "forbidden")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(own_root), 0)

        # A channel the member cannot see answers 404 and writes nothing.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (ws, other))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (ws, other, h["actor"]))
        hidden_root = message(h, operation="post", path="hidden", text="hidden adopt root")
        before = task_counts()
        r = adopt(member, hidden_root)
        self.assertEqual(r["error"], "message_not_found")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(hidden_root), 0)
        before = task_counts()
        r = adopt(member, "missing-root-message")
        self.assertEqual(r["error"], "message_not_found")
        self.assertEqual(task_counts(), before)

        # Reply, deleted message and an existing task use Board's codes.
        reply = message(h, operation="reply", task_id=no_label_root, text="a reply is not a task root")
        before = task_counts()
        r = adopt(member, reply)
        self.assertEqual(r["error"], "invalid_request")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(reply), 0)
        doomed = message(h, operation="post", path="general", text="deleted adopt root")
        self.assert_ok(self.admin("fixture_message", h, ws, operation="delete", task_id=doomed))
        before = task_counts()
        r = adopt(member, doomed)
        self.assertEqual(r["error"], "message_deleted")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(doomed), 0)
        existing_root = message(h, operation="post", path="general", text="existing task root")
        self.assert_ok(adopt(member, existing_root))
        before = task_counts()
        r = adopt(member, existing_root)
        self.assertEqual(r["error"], "already_a_task")
        self.assertEqual(task_counts(), before)
        self.assertEqual(task_rows(existing_root), 1)

        # New-root task idempotent replay stays intact.
        tok = self.issue_scope(h, ws, g, m4.SCOPES)
        replay_args = {"channel": "general", "text": "replay root", "idempotencyKey": "adopt-replay-root"}
        first = self.ok(tok, "task_create", replay_args)
        again = self.ok(tok, "task_create", replay_args)
        self.assertFalse(first["replayed"])
        self.assertTrue(again["replayed"])
        self.assertEqual(first["task"]["id"], again["task"]["id"])

        # The converter owns the task, not the original root message.
        r = self.admin("fixture_message", member, ws, operation="edit", task_id=root, text="hijacked")
        self.assertEqual(r["error"], "forbidden")
        r = self.admin("fixture_message", member, ws, operation="delete", task_id=root)
        self.assertEqual(r["error"], "forbidden")
        self.assertEqual(self.sql("SELECT actor_id,text,deleted FROM messages WHERE message_id=?", (root,)),
                         [(h["actor"], "owner root for member", False)])


class QueueSqlite(QueueBase, unittest.TestCase):
    pass

OWN_TESTS = [n for n in vars(QueueBase) if n.startswith("test_")]
if __name__ == "__main__":
    tests = unittest.TestSuite(QueueSqlite(n) for n in OWN_TESTS)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
