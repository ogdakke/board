#!/usr/bin/env python3
"""Board's `last` feed tests translated to Plasma's native event feed.

Each case runs against a fresh disposable workspace on SQLite or isolated
PostgreSQL. Board source/test reference: pinned
packages/board/test/events-last.test.ts.
"""
import argparse, contextlib, json, os, pathlib, secrets, sys, tempfile
from types import SimpleNamespace
from urllib.parse import urlencode

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures


class Team:
    def __init__(self, browser, base, origin, sql_exec):
        self.browser = browser
        self.base = base
        self.origin = origin
        self.ws = base.rsplit("/", 1)[1]
        self.actor = browser.json_call("/api/session")["actor"]["id"]
        self.sql_exec = sql_exec

    def call(self, route, method="GET", body=None):
        return self.browser.call(route, method, body, 30)

    def ok(self, route, method="GET", body=None):
        status, raw, _ = self.call(route, method, body)
        assert status in (200, 201), (route, status, raw[:300])
        return json.loads(raw) if raw else None

    def events_response(self, **query):
        qs = urlencode({k: str(v) for k, v in query.items()})
        route = self.base + "/events" + ("?" + qs if qs else "")
        status, raw, _ = self.call(route)
        return status, raw.decode("utf-8", "replace")

    def events(self, **query):
        status, body = self.events_response(**query)
        assert status == 200, (status, body[:300])
        return json.loads(body)

    def post(self, channel, text, **extra):
        body = {"channel": channel, "text": text, **extra}
        return self.ok(self.base + "/messages", "POST", body)["message"]

    def edit(self, mid, text):
        return self.ok(self.base + "/messages/" + mid + "/edit", "POST", {"text": text})

    def delete(self, mid):
        return self.ok(self.base + "/messages/" + mid + "/delete", "POST", {})

    def label(self, mid, body):
        return self.ok(self.base + "/messages/" + mid + "/labels", "POST", body)

    def react(self, mid, emoji, remove=False):
        body = {"emoji": emoji}
        if remove:
            body["remove"] = True
        return self.ok(self.base + "/messages/" + mid + "/reactions", "POST", body)

    def task(self, channel, text):
        return self.ok(self.base + "/tasks", "POST", {"channel": channel, "text": text})["task"]

    def block(self, mid, reason):
        return self.ok(self.base + "/tasks/" + mid + "/block", "POST", {"reason": reason})

    def unblock(self, mid):
        return self.ok(self.base + "/tasks/" + mid + "/unblock", "POST", {})


@contextlib.contextmanager
def fresh_team(binary, venv, revision, scratch, providers, pg_native, backend):
    tag = "postgres" if backend == "postgres" else "sqlite"
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"events-last-{tag}-") as raw:
        root = pathlib.Path(raw)
        with db_ctx as db_env:
            port = bench.free_port()
            origin = f"http://127.0.0.1:{port}"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
                "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local",
                "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": origin,
                "BOARD_AUTH_PROVIDER_ROOT": str(providers),
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
                "BOARD_STREAM_IDLE_SECONDS": "5",
                "BLOOD_WORKERS": "8", **db_env,
            }
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            if backend == "postgres":
                import psycopg
                def sql_exec(statement, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as conn:
                        conn.execute(statement.replace("?", "%s"), params)
            else:
                import sqlite3
                sqlite_path = root / "data" / "board.sqlite3"
                def sql_exec(statement, params=()):
                    with sqlite3.connect(sqlite_path, timeout=5) as conn:
                        conn.execute(statement, params)
                        conn.commit()
            with bench.process([binary, "serve"], root, env, port, 60, grace=25):
                owner = bench.Browser(port)
                base, _ = owner.login(proof, 60)
                yield Team(owner, base, origin, sql_exec)


def posted_texts(events):
    return [e["message"]["text"] for e in events if e["type"] == "message.posted"]


def case_newest_board_tree_channel(t):
    for channel, text in (("dev", "one"), ("dev/web", "two"), ("ops", "three"), ("dev", "four")):
        t.post(channel, text)
    assert posted_texts(t.events(last=3)["events"]) == ["two", "three", "four"]
    assert posted_texts(t.events(channel="dev/", last=2)["events"]) == ["two", "four"]
    assert posted_texts(t.events(channel="ops", last=5)["events"]) == ["three"]


def case_continue_from_cursor_and_event(t):
    for text in ("one", "two", "three"):
        t.post("dev", text)
    page = t.events(last=2)
    t.post("ops", "four")
    assert posted_texts(page["events"]) == ["two", "three"]
    assert posted_texts(t.events(after=page["cursor"])["events"]) == ["four"]
    assert posted_texts(t.events(after=page["events"][0]["cursor"])["events"]) == ["three", "four"]


def case_all_shows_last_event_state(t):
    mid = t.post("dev", "first words")["id"]
    t.edit(mid, "last words")
    page = t.events(all="true", last=10)
    assert page["events"][-1]["type"] == "message.edited"
    assert page["events"][-1]["message"]["id"] == mid
    assert page["events"][-1]["message"]["text"] == "last words"


def case_counts_past_page(t):
    t.post("dev", "the one in dev")
    for i in range(230):
        t.post("ops", f"in ops {i}")
    assert posted_texts(t.events(channel="dev", last=1)["events"]) == ["the one in dev"]
    assert posted_texts(t.events(last=2)["events"]) == ["in ops 228", "in ops 229"]


def case_empty_board_cursor(t):
    page = t.events(last=5)
    assert page["events"] == []
    t.post("dev", "the first")
    assert posted_texts(t.events(after=page["cursor"])["events"]) == ["the first"]


def case_constraints(t):
    cursor = t.events()["cursor"]
    for query in ({"last": 5, "after": cursor}, {"last": 5, "wait": 1}, {"last": 101}):
        status, body = t.events_response(**query)
        assert status == 400, (query, status, body[:160])


def case_stream_starts_with_last_then_follows(t):
    for text in ("one", "two", "three"):
        t.post("dev", text)
    page = t.events(last=2)
    seen = [e["message"]["text"] for e in page["events"]]
    assert seen == ["two", "three"]
    t.post("dev", "four")
    seen.extend(posted_texts(t.events(after=page["cursor"])["events"]))
    assert seen == ["two", "three", "four"]


def case_deleted_message_tombstone(t):
    mid = t.post("dev", "secret words")["id"]
    t.delete(mid)
    status, body = t.events_response(all="true", last=20)
    assert status == 200
    assert "secret words" not in body
    posted = next(e for e in json.loads(body)["events"] if e["type"] == "message.posted")
    assert posted["message"]["id"] == mid and posted["message"]["deleted"] is True


def case_edited_message_shows_current_text(t):
    mid = t.post("dev", "first words")["id"]
    t.edit(mid, "last words")
    status, body = t.events_response(all="true", last=20)
    assert status == 200 and "first words" not in body
    posted = next(e for e in json.loads(body)["events"] if e["type"] == "message.posted")
    assert posted["payload"]["text"] == "last words"
    assert posted["message"]["text"] == "last words"


def case_text_filter_uses_current_text(t):
    mid = t.post("dev", "the falcon landed")["id"]
    t.post("dev", "a falcon again")
    t.delete(mid)
    assert posted_texts(t.events(text="falcon", last=10)["events"]) == ["a falcon again"]


def case_label_change_keeps_only_current_values(t):
    mid = t.post("dev", "labelled")["id"]
    t.label(mid, {"set": {"stage": "value-since-replaced", "kind": "value-since-removed"}})
    t.label(mid, {"set": {"stage": "value-it-has"}})
    t.label(mid, {"unset": ["kind"]})
    gone = t.post("dev", "to delete")["id"]
    t.label(gone, {"set": {"stage": "value-of-a-deleted-message"}})
    t.delete(gone)
    status, body = t.events_response(all="true", last=50)
    assert status == 200
    for value in ("value-since-replaced", "value-since-removed", "value-of-a-deleted-message"):
        assert value not in body
    events = json.loads(body)["events"]
    sets = [e["payload"]["set"] for e in events if e["type"] == "labels.changed"]
    assert sets == [{}, {"stage": "value-it-has"}, {}, {}], sets


def case_removed_reaction_is_left_out(t):
    mid = t.post("dev", "reacted to")["id"]
    t.react(mid, "eyes")
    t.react(mid, "eyes", remove=True)
    t.react(mid, "tada")
    events = t.events(all="true", last=50)["events"]
    kinds = [e["type"] for e in events if e["type"].startswith("reaction.")]
    assert kinds == ["reaction.added"], kinds


def case_lifted_task_hold_reason_is_left_out(t):
    task = t.task("work", "ship it")
    t.block(task["id"], "reason-of-a-hold-since-lifted")
    status, body = t.events_response(all="true", last=50)
    assert status == 200 and "reason-of-a-hold-since-lifted" in body
    t.unblock(task["id"])
    status, body = t.events_response(all="true", last=50)
    assert status == 200 and "reason-of-a-hold-since-lifted" not in body


def case_inherited_property_names_are_safe(t):
    mid = t.post("dev", "here")["id"]
    # Board's `carried` guards inherited property names at read time. Plasma
    # refuses those keys at the label boundary, so translate the guarantee as
    # a boundary refusal plus exact-match filtering of a benign label.
    for key in ("constructor", "prototype", "__proto__", "toString"):
        status, raw, _ = t.call(
            t.base + "/messages/" + mid + "/labels", "POST", {"set": {key: "value"}})
        assert status == 400, (key, status, raw[:160])
        assert json.loads(raw)["error"]["code"] == "invalid_request"
    t.label(mid, {"set": {"safe": "value"}})
    t.label(mid, {"unset": ["safe"]})
    events = t.events(all="true", last=50)["events"]
    sets = [e["payload"]["set"] for e in events if e["type"] == "labels.changed"]
    assert sets and all(s == {} for s in sets), sets


def case_last_counts_first_then_projects(t):
    mid = t.post("dev", "counted")["id"]
    t.react(mid, "eyes")
    t.react(mid, "tada")
    t.react(mid, "eyes", remove=True)
    page = t.events(all="true", last=2)
    assert len(page["events"]) == 1, [(e["type"], e["payload"].get("emoji")) for e in page["events"]]
    assert page["events"][0]["type"] == "reaction.added"
    assert page["events"][0]["payload"]["emoji"] == "party"


def case_text_filter_old_matched_new_does_not(t):
    mid = t.post("dev", "old token")["id"]
    t.edit(mid, "new phrase")
    page = t.events(text="old", last=10)
    kinds = [e["type"] for e in page["events"]]
    assert kinds == ["message.edited"], kinds
    assert page["events"][0]["message"]["id"] == mid
    assert page["events"][0]["message"]["text"] == "new phrase"


def case_text_filter_new_matches_old_did_not(t):
    mid = t.post("dev", "old phrase")["id"]
    t.edit(mid, "new token")
    page = t.events(text="new", last=10)
    kinds = [e["type"] for e in page["events"]]
    assert kinds == ["message.edited"], kinds
    assert page["events"][0]["message"]["id"] == mid
    assert page["events"][0]["message"]["text"] == "new token"


def case_reaction_presence_above_budget(t):
    mid = t.post("dev", "many reactions")["id"]
    fake_actor = "x" * 2048
    t.sql_exec(
        "INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",
        (fake_actor, "agent", None, "fake", "Fake", None, True))
    rows = [f"a{i:04d}" for i in range(90)]
    sql = "INSERT INTO reactions(workspace_id,message_id,emoji,actor_id) VALUES " + ",".join("(?,?,?,?)" for _ in rows)
    params = []
    for emoji in rows:
        params.extend((t.ws, mid, emoji, fake_actor))
    t.sql_exec(sql, tuple(params))
    t.react(mid, "eyes")
    page = t.events(last=1)
    assert len(page["events"]) == 1, page["events"]
    event = page["events"][0]
    assert event["type"] == "reaction.added"
    assert event["payload"]["emoji"] == "eyes"
    assert event["message"]["id"] == mid
    assert "eyes" in event["message"]["reactions"]


CASES = [
    ("newest_board_tree_channel", case_newest_board_tree_channel),
    ("continue_from_cursor_and_event", case_continue_from_cursor_and_event),
    ("all_shows_last_event_state", case_all_shows_last_event_state),
    ("counts_past_page", case_counts_past_page),
    ("empty_board_cursor", case_empty_board_cursor),
    ("constraints", case_constraints),
    ("stream_starts_with_last_then_follows", case_stream_starts_with_last_then_follows),
    ("deleted_message_tombstone", case_deleted_message_tombstone),
    ("edited_message_shows_current_text", case_edited_message_shows_current_text),
    ("text_filter_uses_current_text", case_text_filter_uses_current_text),
    ("label_change_keeps_only_current_values", case_label_change_keeps_only_current_values),
    ("removed_reaction_is_left_out", case_removed_reaction_is_left_out),
    ("lifted_task_hold_reason_is_left_out", case_lifted_task_hold_reason_is_left_out),
    ("inherited_property_names_are_safe", case_inherited_property_names_are_safe),
    ("last_counts_first_then_projects", case_last_counts_first_then_projects),
    ("text_filter_old_matched_new_does_not", case_text_filter_old_matched_new_does_not),
    ("text_filter_new_matches_old_did_not", case_text_filter_new_matches_old_did_not),
    ("reaction_presence_above_budget", case_reaction_presence_above_budget),
]


def run_backend(binary, venv, revision, scratch, pg_native, backend):
    tag = "postgres" if backend == "postgres" else "sqlite"
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"events-last-providers-{tag}-") as raw:
        providers = pathlib.Path(raw) / "providers"
        providers.mkdir()
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=revision), providers)
        for name, case in CASES:
            with fresh_team(binary, venv, revision, scratch, providers, pg_native, backend) as team:
                case(team)
            print(f"PASS {tag} events-last {name}")
    print(f"PASS {tag}: newest last, continuation, all, filters, current message content, carried labels/reactions/task holds")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--pg-native", type=pathlib.Path)
    p.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    a.venv = a.venv.resolve()
    a.scratch = a.scratch.resolve()
    if a.backend in ("postgres", "both"):
        assert a.pg_native, "--pg-native is required for postgres"
        a.pg_native = a.pg_native.resolve()
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True)
    backends = ["sqlite", "postgres"] if a.backend == "both" else [a.backend]
    for backend in backends:
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend)


if __name__ == "__main__":
    main()
