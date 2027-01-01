#!/usr/bin/env python3
"""Check Plasma's own POST /attachments route and its negative cases.

Uses a disposable native listener with the signed fixture and browser session
headers (server bearer auth is not changed). Sends raw file bytes with no
x-board-channel, content-type and x-board-filename, checks the returned 201
attachment, staged read, message link and stored bytes. Also checks read-only
role and x-board-can refusals leave no row/blob, another user cannot read or
link a staged file and gets the missing-id answer, profile uploads honour
x-board-profile and share by root principal, rights revoked between the two
upload transactions leave the row unusable, a bounded expiry cleanup triggered
by upload_unplaced removes only expired unlinked rows, and a file linked into
a restricted channel is hidden from a non-member. Runs on SQLite and PostgreSQL.
"""
import argparse, base64, contextlib, json, os, pathlib, secrets, sys, tempfile, time, urllib.parse
from types import SimpleNamespace

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa
import bench


def need(ok, msg):
    if not ok:
        raise AssertionError(msg)


def error_code(raw):
    try:
        return json.loads(raw).get("error", {}).get("code")
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    binary = a.binary.resolve(); venv = a.venv.resolve(); scratch = a.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    pg = a.backend == "postgres"
    with fixtures.database(a.pg_native, pg) as db_env, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-files-pack-") as pack, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-files-data-") as data:
        packs = pathlib.Path(pack); root = pathlib.Path(data)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=a.revision), packs)
        port = bench.free_port(); browser = bench.Browser(port)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
               "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
               "BOARD_PUBLIC_URL": browser.origin, "BOARD_MODE": "single", "BOARD_AUTH_PROVIDER_ROOT": str(packs),
               "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
               "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
               "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
               **db_env, "BOARD_STORAGE_DRIVER": "local"}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            owner_actor = browser.json_call("/api/session")["actor"]["id"]
            browser.json_call(base + "/channels", "POST", {"path": "integration"})

            def call(who, path, method="GET", body=None, headers=None):
                h = who.headers(method != "GET")
                if headers:
                    h.update(headers)
                raw_body = json.dumps(body).encode() if body is not None else None
                return bench.request(port, path, method, raw_body, h, 30)

            def upload(who, data, name, media="application/octet-stream", headers_extra=None):
                headers = who.headers(True)
                headers.update({"Content-Type": media,
                                "X-Board-Filename": urllib.parse.quote(name, safe="!~*'()-_.")})
                if headers_extra:
                    headers.update(headers_extra)
                st, raw, _ = bench.request(port, base + "/attachments", "POST", data, headers, 30)
                return st, raw

            def enroll(role, code, email):
                invitation = browser.json_call("/api/invitations/issue", "POST",
                                               {"workspaceId": ws, "role": role, "email": email})
                who = bench.Browser(port)
                who.csrf = who.json_call("/api/session")["csrf"]
                invite = who.json_call("/auth/google/start", "POST",
                                       {"enrollment": "invite", "workspaceId": ws, "token": invitation["token"]})
                state = urllib.parse.parse_qs(urllib.parse.urlsplit(invite["authorizationUrl"]).query)["state"][0]
                st, _, _ = who.call("/auth/google/callback?" +
                                    urllib.parse.urlencode({"state": state, "code": code}))
                need(st == 303, f"invite {code} callback status {st}")
                info = who.json_call("/api/session")
                need(info["state"] == "signedIn", f"invite {code} session {info}")
                who.csrf = info["csrf"]
                return who, info["actor"]["id"]

            objects = root / "data" / "objects"

            def blob_state():
                if not objects.exists():
                    return []
                return sorted((str(p.relative_to(objects)), p.stat().st_size)
                              for p in objects.rglob("*") if p.is_file())

            def attachment_count():
                return fixtures.db_query(root, env, pg,
                                         "SELECT count(*) FROM attachments WHERE workspace_id=?", (ws,))[0][0]

            def blob_present(key):
                return any(rel == key or rel.endswith("/" + key) for rel, _ in blob_state())

            payload = bytes(range(256)) * 4
            name = "Sp ace % ü.bin"
            st, raw = upload(browser, payload, name, "application/octet-stream")
            need(st == 201, f"small upload status {st} {raw[:300]!r}")
            att = json.loads(raw)["attachment"]
            need(att["name"] == name and att["type"] == "application/octet-stream" and att["size"] == len(payload), att)
            # Staged upload is readable by its uploader before linking and not tied to a channel yet.
            st, got, _ = browser.call(base + "/attachments/" + att["id"])
            need(st == 200 and got == payload, f"staged read {st} {len(got) if isinstance(got, (bytes, bytearray)) else got!r}")
            linked = browser.json_call(base + "/messages", "POST",
                                       {"channel": "integration", "text": "small linked", "attachments": [att["id"]]})
            need(linked["message"]["attachments"] == [att], linked)
            linked_attachment_id = att["id"]
            st, got, _ = browser.call(base + "/attachments/" + linked_attachment_id)
            need(st == 200 and got == payload, f"linked read {st}")
            # Empty file follows Board's invalid_request; exactly 4 MiB is accepted; 4 MiB + 1 is refused.
            st, raw = upload(browser, b"", "empty.bin")
            need(st == 400, f"empty status {st} {raw[:200]!r}")
            four = b"m" * (4 * 1024 * 1024)
            st, raw = upload(browser, four, "four.bin")
            need(st == 201 and json.loads(raw)["attachment"]["size"] == len(four), f"4MiB status {st} {raw[:200]!r}")
            st, raw = upload(browser, four + b"x", "over.bin")
            need(st == 413, f"4MiB+1 status {st} {raw[:200]!r}")

            # Read-only member (viewer) has no post/sync anywhere: refused before row/blob.
            viewer, _ = enroll("viewer", "intruder", "intruder@example.invalid")
            rows_before = attachment_count(); blobs_before = blob_state()
            st, raw = upload(viewer, b"viewer cannot upload", "viewer.bin")
            need(st == 403 and error_code(raw) == "forbidden", f"viewer upload {st} {raw[:200]!r}")
            need(attachment_count() == rows_before and blob_state() == blobs_before,
                 "read-only viewer upload left a row or blob")

            # Caller narrowed to read only via x-board-can is refused before row/blob.
            rows_before = attachment_count(); blobs_before = blob_state()
            st, raw = upload(browser, b"narrowed cannot upload", "narrowed.bin",
                             headers_extra={"X-Board-Can": "*=read"})
            need(st == 403 and error_code(raw) == "forbidden", f"narrowed upload {st} {raw[:200]!r}")
            need(attachment_count() == rows_before and blob_state() == blobs_before,
                 "x-board-can read-only upload left a row or blob")

            # Malformed profile/can and the retired x-board-scope header keep
            # the exact other-route error and create nothing.
            for bad_headers, expected_code in (
                ({"X-Board-Can": "*=nope"}, "invalid_scope"),
                ({"X-Board-Profile": "not a profile"}, "invalid_profile"),
                ({"X-Board-Scope": "*=read"}, "invalid_scope"),
            ):
                rows_before = attachment_count(); blobs_before = blob_state()
                st, raw = upload(browser, b"bad header upload", "bad-header.bin", headers_extra=bad_headers)
                need(st == 400 and error_code(raw) == expected_code,
                     f"bad header upload {bad_headers} {st} {raw[:200]!r}")
                other_st, other_raw, _ = call(
                    browser, base + "/messages", "POST",
                    {"channel": "integration", "text": "bad header reference"}, headers=bad_headers)
                need(other_st == st and other_raw == raw,
                     f"bad header error differs from messages route: {bad_headers} {st} {raw[:200]!r} vs {other_st} {other_raw[:200]!r}")
                need(attachment_count() == rows_before and blob_state() == blobs_before,
                     f"bad header upload left a row or blob: {bad_headers}")

            # A second member cannot read or link another user's staged file, and
            # gets the exact same answer as for an id that does not exist.
            member, _ = enroll("member", "member", "member@example.invalid")
            missing_id = "missing" + secrets.token_urlsafe(15)
            staged_bytes = b"owner staged private bytes"
            st, raw = upload(browser, staged_bytes, "staged.bin")
            need(st == 201, f"staged upload {st} {raw[:200]!r}")
            staged = json.loads(raw)["attachment"]
            st_missing_get, raw_missing_get, _ = member.call(base + "/attachments/" + missing_id)
            st_other_get, raw_other_get, _ = member.call(base + "/attachments/" + staged["id"])
            need(st_other_get == 404 and st_other_get == st_missing_get and raw_other_get == raw_missing_get,
                 f"foreign staged read differs from missing: {st_other_get} {raw_other_get[:200]!r} vs "
                 f"{st_missing_get} {raw_missing_get[:200]!r}")
            st_missing_link, raw_missing_link, _ = call(
                member, base + "/messages", "POST",
                {"channel": "integration", "text": "foreign staged link", "attachments": [missing_id]})
            st_other_link, raw_other_link, _ = call(
                member, base + "/messages", "POST",
                {"channel": "integration", "text": "foreign staged link", "attachments": [staged["id"]]})
            need(st_other_link == st_missing_link and raw_other_link == raw_missing_link,
                 f"foreign staged link differs from missing: {st_other_link} {raw_other_link[:200]!r} vs "
                 f"{st_missing_link} {raw_missing_link[:200]!r}")
            need(st_other_link >= 400, f"foreign staged link unexpectedly succeeded: {st_other_link}")
            need(fixtures.db_query(root, env, pg,
                                   "SELECT count(*) FROM messages WHERE workspace_id=? AND text=?",
                                   (ws, "foreign staged link"))[0][0] == 0,
                 "foreign staged link created a message")
            st, got, _ = browser.call(base + "/attachments/" + staged["id"])
            need(st == 200 and got == staged_bytes, f"owner lost staged read {st}")

            # Pinned Board ownership: writeUpload records uploadedBy principal.id
            # (a2.ts:865), ownUpload compares upload.uploadedBy === caller.id
            # (blob.ts:77), and attachmentReadable/attachmentsFor pass the root
            # principal (a2.ts:383-384, 464-468). A profile's actor id adds
            # +profile (actors.ts:65-67) but the principal stays the same, so the
            # same profile, root, and a sibling profile all read/link a staged
            # upload. Plasma stores the acting profile actor as owner_actor_id
            # and shares by principal_of.
            profile_uploads = {}
            for label, data in (("same", b"profile same"), ("root", b"profile root"),
                                ("sibling", b"profile sibling")):
                st, raw = upload(browser, data, f"profile-{label}.bin",
                                 headers_extra={"X-Board-Profile": "alice"})
                need(st == 201, f"profile upload {label} {st} {raw[:200]!r}")
                att = json.loads(raw)["attachment"]
                rows = fixtures.db_query(
                    root, env, pg,
                    "SELECT owner_actor_id,status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                    (ws, att["id"]))
                need(rows == [(owner_actor + "+alice", "staged")],
                     f"profile upload owner/status {rows}")
                profile_uploads[label] = (att, data)
            for label, (att, data) in profile_uploads.items():
                for who_label, headers in (("alice", {"X-Board-Profile": "alice"}),
                                           ("root", {}),
                                           ("bob", {"X-Board-Profile": "bob"})):
                    st, got, _ = call(browser, base + "/attachments/" + att["id"], "GET", headers=headers)
                    need(st == 200 and got == data,
                         f"profile upload {label} read as {who_label}: {st} {got[:80]!r}")
            st, raw, _ = member.call(base + "/attachments/" + profile_uploads["same"][0]["id"])
            need(st == 404 and raw == raw_missing_get,
                 f"another principal read profile upload: {st} {raw[:200]!r} vs {raw_missing_get[:200]!r}")
            st, raw, _ = call(
                member, base + "/messages", "POST",
                {"channel": "integration", "text": "profile foreign link",
                 "attachments": [profile_uploads["same"][0]["id"]]})
            need(st == 404 and raw == raw_missing_link,
                 f"another principal link profile upload: {st} {raw[:200]!r} vs {raw_missing_link[:200]!r}")
            for label, headers, actor, profile, text in (
                ("same", {"X-Board-Profile": "alice"}, owner_actor + "+alice", "alice", "profile same link"),
                ("root", {}, owner_actor, None, "profile root link"),
                ("sibling", {"X-Board-Profile": "bob"}, owner_actor + "+bob", "bob", "profile sibling link"),
            ):
                att, _ = profile_uploads[label]
                st, raw, _ = call(
                    browser, base + "/messages", "POST",
                    {"channel": "integration", "text": text, "attachments": [att["id"]]},
                    headers=headers)
                need(st == 201, f"profile upload {label} link {st} {raw[:200]!r}")
                message = json.loads(raw)["message"]
                need(message["by"]["actor"] == actor and message["by"]["profile"] == profile,
                     f"profile upload {label} by {message['by']}")
                rows = fixtures.db_query(
                    root, env, pg,
                    "SELECT owner_actor_id,status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                    (ws, att["id"]))
                need(rows == [(owner_actor + "+alice", "attached")],
                     f"profile upload {label} linked row {rows}")

            # Rights revoked between the two upload transactions leave the upload
            # orphaned and unusable. A test trigger changes the uploader's role to
            # viewer when the first transaction commits its pending row, before the
            # finalizing transaction runs.
            revoker, revoker_actor = enroll("member", "link", "new@example.invalid")
            if pg:
                fixtures.db_query(root, env, pg,
                    "CREATE OR REPLACE FUNCTION cli_files_revoke_upload() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN IF NEW.status='pending' THEN UPDATE memberships SET role='viewer' "
                    "WHERE workspace_id=NEW.workspace_id AND user_id=(SELECT user_id FROM actors WHERE actor_id=NEW.owner_actor_id); "
                    "END IF; RETURN NEW; END $$")
                fixtures.db_query(root, env, pg,
                    "CREATE TRIGGER cli_files_revoke_after_upload AFTER INSERT ON attachments "
                    "FOR EACH ROW EXECUTE FUNCTION cli_files_revoke_upload()")
            else:
                fixtures.db_query(root, env, pg,
                    "CREATE TRIGGER cli_files_revoke_after_upload AFTER INSERT ON attachments "
                    "WHEN NEW.status='pending' BEGIN "
                    "UPDATE memberships SET role='viewer' WHERE workspace_id=NEW.workspace_id "
                    "AND user_id=(SELECT user_id FROM actors WHERE actor_id=NEW.owner_actor_id); END")
            try:
                st, raw = upload(revoker, b"revoked mid-upload", "revoked.bin")
            finally:
                if pg:
                    fixtures.db_query(root, env, pg,
                        "DROP TRIGGER IF EXISTS cli_files_revoke_after_upload ON attachments")
                    fixtures.db_query(root, env, pg, "DROP FUNCTION IF EXISTS cli_files_revoke_upload()")
                else:
                    fixtures.db_query(root, env, pg,
                        "DROP TRIGGER IF EXISTS cli_files_revoke_after_upload")
            need(st == 403 and error_code(raw) == "forbidden", f"revoked upload {st} {raw[:300]!r}")
            rows = fixtures.db_query(
                root, env, pg,
                "SELECT attachment_id,status FROM attachments WHERE workspace_id=? AND owner_actor_id=? AND name=?",
                (ws, revoker_actor, "revoked.bin"))
            need(len(rows) == 1 and rows[0][1] == "orphan", f"revoked upload row {rows}")
            revoked_id = rows[0][0]
            # Restore the member's role so the checks below reach the orphaned
            # attachment itself rather than failing on message.create.
            fixtures.db_query(root, env, pg,
                              "UPDATE memberships SET role='member' WHERE workspace_id=? "
                              "AND user_id=(SELECT user_id FROM actors WHERE actor_id=?)",
                              (ws, revoker_actor))
            st, raw, _ = revoker.call(base + "/attachments/" + revoked_id)
            need(st == 404, f"orphaned upload read {st} {raw[:200]!r}")
            st_missing, raw_missing, _ = call(
                revoker, base + "/messages", "POST",
                {"channel": "integration", "text": "revoked link", "attachments": [missing_id]})
            st_revoked, raw_revoked, _ = call(
                revoker, base + "/messages", "POST",
                {"channel": "integration", "text": "revoked link", "attachments": [revoked_id]})
            need(st_revoked == st_missing and raw_revoked == raw_missing and st_revoked >= 400,
                 f"orphaned upload link differs from missing: {st_revoked} {raw_revoked[:200]!r} vs "
                 f"{st_missing} {raw_missing[:200]!r}")
            need(fixtures.db_query(root, env, pg,
                                   "SELECT count(*) FROM messages WHERE workspace_id=? AND text=?",
                                   (ws, "revoked link"))[0][0] == 0,
                 "orphaned upload link created a message")

            # A file linked into a restricted channel is hidden from a non-member.
            chan = browser.json_call(base + "/channels", "POST", {"path": "secret"})
            secret_id = chan["channel"]["id"]
            fixtures.db_query(root, env, pg,
                              "UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",
                              (ws, secret_id))
            fixtures.db_query(root, env, pg,
                              "INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES (?,?,?)",
                              (ws, secret_id, owner_actor))
            secret_bytes = b"restricted channel bytes"
            st, raw = upload(browser, secret_bytes, "secret.bin")
            need(st == 201, f"secret upload {st} {raw[:200]!r}")
            secret = json.loads(raw)["attachment"]
            posted = browser.json_call(base + "/messages", "POST",
                                       {"channel": "secret", "text": "restricted link",
                                        "attachments": [secret["id"]]})
            need(posted["message"]["attachments"][0]["id"] == secret["id"], posted)
            rows = fixtures.db_query(
                root, env, pg, "SELECT channel_id,status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, secret["id"]))
            need(rows == [(secret_id, "attached")], rows)
            st, got, _ = browser.call(base + "/attachments/" + secret["id"])
            need(st == 200 and got == secret_bytes, f"owner restricted read {st}")
            st_other, raw_other, _ = member.call(base + "/attachments/" + secret["id"])
            st_missing, raw_missing, _ = member.call(base + "/attachments/" + missing_id)
            need(st_other == 404 and st_other == st_missing and raw_other == raw_missing,
                 f"restricted attachment visible to non-member: {st_other} {raw_other[:200]!r} vs "
                 f"{st_missing} {raw_missing[:200]!r}")

            # upload_unplaced runs the same bounded expiry cleanup as direct_start:
            # expired unlinked quarantine rows are orphaned and their objects
            # deleted best-effort; linked and unexpired rows are untouched.
            expired = []
            for i in range(2):
                data = f"expired upload {i}".encode()
                st, raw = upload(browser, data, f"expired-{i}.bin")
                need(st == 201, f"expired seed {i} {st} {raw[:200]!r}")
                att = json.loads(raw)["attachment"]
                row = fixtures.db_query(
                    root, env, pg,
                    "SELECT object_key,status,expires_ms FROM attachments WHERE workspace_id=? AND attachment_id=?",
                    (ws, att["id"]))[0]
                need(row[1] == "staged" and row[2] > 0, f"expired seed row {row}")
                expired.append((att["id"], row[0]))
            unexpired_bytes = b"unexpired stays"
            st, raw = upload(browser, unexpired_bytes, "stay-unexpired.bin")
            need(st == 201, f"unexpired seed {st} {raw[:200]!r}")
            unexpired = json.loads(raw)["attachment"]
            unexpired_key = fixtures.db_query(
                root, env, pg, "SELECT object_key FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, unexpired["id"]))[0][0]
            linked_key = fixtures.db_query(
                root, env, pg, "SELECT object_key FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, linked_attachment_id))[0][0]
            for expired_id, _ in expired:
                fixtures.db_query(root, env, pg,
                                  "UPDATE attachments SET expires_ms=0 WHERE workspace_id=? AND attachment_id=?",
                                  (ws, expired_id))
            trigger_started = time.monotonic()
            st, raw = upload(browser, b"trigger cleanup", "trigger-cleanup.bin")
            trigger_elapsed = time.monotonic() - trigger_started
            need(st == 201, f"cleanup trigger upload {st} {raw[:200]!r}")
            trigger = json.loads(raw)["attachment"]
            need(trigger_elapsed < 5.0, f"cleanup upload was slow: {trigger_elapsed:.3f}s")
            for expired_id, expired_key in expired:
                rows = fixtures.db_query(
                    root, env, pg, "SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                    (ws, expired_id))
                need(rows == [("deleted",)], f"expired upload row {expired_id}: {rows}")
                need(not blob_present(expired_key), f"expired blob remained: {expired_key}")
            rows = fixtures.db_query(
                root, env, pg, "SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, unexpired["id"]))
            need(rows == [("staged",)], f"unexpired row changed: {rows}")
            need(blob_present(unexpired_key), "unexpired blob deleted")
            st, got, _ = browser.call(base + "/attachments/" + unexpired["id"])
            need(st == 200 and got == unexpired_bytes, f"unexpired read {st}")
            rows = fixtures.db_query(
                root, env, pg, "SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, linked_attachment_id))
            need(rows == [("attached",)], f"linked row changed: {rows}")
            need(blob_present(linked_key), "linked blob deleted")
            st, got, _ = browser.call(base + "/attachments/" + linked_attachment_id)
            need(st == 200 and got == payload, f"linked read after cleanup {st}")
            rows = fixtures.db_query(
                root, env, pg, "SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",
                (ws, trigger["id"]))
            need(rows == [("staged",)], f"trigger upload row {rows}")
            st, got, _ = browser.call(base + "/attachments/" + trigger["id"])
            need(st == 200 and got == b"trigger cleanup", f"trigger upload read {st}")
            print(f"{a.backend} cleanup trigger {trigger_elapsed*1000:.1f}ms")
            print(f"{a.backend} Plasma POST /attachments accepts Board one-request uploads and negative cases PASS")
        need(proc.returncode == 0, f"server exited {proc.returncode}")


if __name__ == "__main__":
    main()
