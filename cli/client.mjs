/** Native `board client` helper: official MCP 2.6.0 SDK over pinned modern HTTP.
 * Invoked only by native trusted-install launcher, JSON stdin/stdout IPC.
 * No environment-based credential, no secret command-line args, no redirects.
 */
import {
  Client,
  StreamableHTTPClientTransport,
} from "@modelcontextprotocol/client";
import { createServer } from "node:http";
import fs from "node:fs";
import path from "node:path";
import { createHash, randomBytes } from "node:crypto";
import { pathToFileURL } from "node:url";
const VERSION = "2026-07-28",
  CAP = 1_048_576,
  MAX_REQUEST = 1_048_576,
  // The storage contract's ceiling. The server enforces the operator's lower limit.
  MAX_FILE = 104_857_600,
  // Matches the longest request a server can be configured to allow.
  TRANSFER_MS = 300_000;
const READ = [
  "board_workspace_get",
  "board_channels_list",
  "board_channel_messages",
  "board_thread_get",
  "board_schemas_list",
  "board_schema_get",
];
const WRITE = ["board_post", "board_reply"];
const TASK_READ = ["board_task_get"];
const TASK_WORK = [
  "board_task_claim",
  "board_task_renew",
  "board_task_release",
  "board_task_complete",
  "board_task_fail",
  "board_task_block",
];
const ERRORS = {
  invalid_request: [64, "Invalid input."],
  invalid_attachment: [64, "Invalid attachment name or metadata."],
  text_too_long: [64, "Text exceeds limit."],
  too_large: [64, "File exceeds this server's upload limit."],
  invalid_after: [64, "Invalid reply anchor."],
  invalid_schema_id: [64, "Invalid schema ID; use name@version."],
  invalid_schema: [64, "Invalid structural schema definition."],
  invalid_block: [64, "Structured message block does not match its schema."],
  schema_not_found: [66, "Schema version does not exist."],
  schema_immutable: [1, "A registered schema version never changes; choose a new version."],
  reserved_schema: [1, "Built-in schema names are reserved."],
  too_many_schemas: [64, "The workspace holds at most 500 custom schema versions."],
  not_found: [66, "Resource not found or not visible."],
  unsupported_feature: [69, "Operation is not supported."],
  forbidden: [77, "Scope or grant denied."],
  unauthorized: [77, "Credential rejected or expired."],
  duplicate_id: [
    1,
    "Idempotency key already belongs to a different operation.",
  ],
  newer_message: [1, "A newer message exists; inspect before retry."],
  message_deleted: [1, "Message deleted."],
  task_claimed: [1, "Task already claimed."],
  task_waiting: [1, "Task waiting."],
  task_blocked: [1, "Task blocked."],
  task_finished: [1, "Task finished."],
  cursor_invalid: [64, "Invalid event cursor."],
  cursor_expired: [1, "Event cursor expired. Resynchronize before continuing."],
  cursor_scope_changed: [77, "Event cursor scope changed. Resynchronize under the current grant."],
  revision_conflict: [1, "Item changed. Read the current version before retrying."],
  task_assigned: [1, "Task assigned elsewhere."],
  not_in_inbox: [66, "Item is not in your inbox."],
  label_conflict: [1, "A label changed. Read the message before retrying."],
  reserved_label: [64, "This label key belongs to Plasma."],
  too_many_labels: [64, "A message holds at most 64 labels."],
  batch_too_large: [64, "A batch holds at most 100 tasks."],
  claim_lost: [1, "Task lease proof expired or no longer valid."],
  unavailable: [
    75,
    "Operation unavailable or outcome uncertain; verify before retry.",
  ],
};
class Failure extends Error {
  constructor(code, error, message) {
    super(message);
    this.code = code;
    this.error = error;
  }
}
const fail = (code, error, message) => {
  throw new Failure(code, error, message);
};
const protocol = () =>
  fail(
    75,
    "protocol",
    "Invalid native MCP response; verify mutation outcome before retry.",
  );
const usage = () => fail(64, "usage", "Invalid client command or options.");
const config = () =>
  fail(
    78,
    "invalid_config",
    "Missing or unsafe protected client credential/configuration.",
  );
const unsupported = () =>
  fail(
    69,
    "unsupported",
    "Operation is not implemented by the current native network client.",
  );
const obj = (v) => {
  if (
    !v ||
    typeof v !== "object" ||
    Array.isArray(v) ||
    !(
      Object.getPrototypeOf(v) === Object.prototype ||
      Object.getPrototypeOf(v) === null
    )
  )
    protocol();
  return v;
};
const keys = (v, expected) => {
  if (
    Object.keys(v).length !== expected.length ||
    expected.some((x) => !Object.hasOwn(v, x))
  )
    protocol();
};
const str = (v) => {
  if (typeof v !== "string") protocol();
  return v;
};
const int = (v) => {
  if (!Number.isSafeInteger(v) || v < 0) protocol();
  return v;
};
const bool = (v) => {
  if (typeof v !== "boolean") protocol();
  return v;
};
const nullable = (v, f) => (v === null ? null : f(v));
const arr = (v, f, max = 50) => {
  if (!Array.isArray(v) || v.length > max) protocol();
  return v.map(f);
};
const tokenFormat = (v) =>
  typeof v === "string" &&
  /^[A-Za-z0-9._~+\/-]+=*$/.test(v) &&
  v.length >= 32 &&
  v.length <= 4096;
const id = (v) => {
  if (
    typeof v !== "string" ||
    !v ||
    Buffer.byteLength(v) > 128 ||
    v.includes("\0")
  )
    usage();
  return v;
};
const channelPath = (v) => {
  if (
    typeof v !== "string" ||
    v.length > 2048 ||
    !/^[a-z0-9][a-z0-9_-]*(\/[a-z0-9][a-z0-9_-]*)*$/.test(v)
  )
    usage();
  return v;
};
const textValue = (v) => {
  if (
    typeof v !== "string" ||
    !v.trim() ||
    v.length > 10000 ||
    v.includes("\0")
  )
    usage();
  return v;
};
const idKey = (v) => {
  if (
    typeof v !== "string" ||
    !v ||
    Buffer.byteLength(v) > 200 ||
    v.includes("\0")
  )
    usage();
  return v;
};
const cursor = (v) => {
  if (
    typeof v !== "string" ||
    !v ||
    Buffer.byteLength(v) > 5500 ||
    v.includes("\0")
  )
    usage();
  return v;
};
function integer(v, min, max) {
  if (typeof v !== "string" || !/^\d+$/.test(v)) usage();
  const n = Number(v);
  if (!Number.isSafeInteger(n) || n < min || n > max) usage();
  return n;
}
function page(o) {
  return {
    ...(o.limit !== undefined ? { limit: integer(o.limit, 1, 50) } : {}),
    ...(o.cursor !== undefined ? { cursor: cursor(o.cursor) } : {}),
  };
}
const ALL_FLAGS = new Set([
  "revision",
  "emoji",
  "attach",
  "name",
  "type",
  "output",
  "version",
  "start",
  "assigned",
  "needs",
  "client-id",
  "redirect-uri",
  "scope",
  "client-root",
  "local-development",
  "server",
  "credential-file",
  "workspace",
  "json",
  "channel",
  "root",
  "parent",
  "after",
  "text",
  "file-text",
  "id",
  "limit",
  "cursor",
  "lease-seconds",
  "result",
  "reason",
  "kind",
  "state",
  "query",
  "by",
  "mentions",
  "from",
  "re",
  "timeout",
  "proof-file",
  "label",
  "labels",
  "set",
  "unset",
  "if",
  "until",
  "thread",
  "file-tasks",
  "schema",
  "description",
  "owner",
  "for",
  "latest",
]);
const GLOBAL = [
  "client-root",
  "local-development",
  "server",
  "credential-file",
  "workspace",
  "json",
];
export function parse(argv) {
  if (
    !Array.isArray(argv) ||
    argv.length > 64 ||
    argv.some((x) => typeof x !== "string" || x.includes("\0"))
  )
    usage();
  const o = Object.create(null),
    words = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const k = a.slice(2);
      const repeated = k === "from" || k === "label";
      if (!ALL_FLAGS.has(k) || (!repeated && Object.hasOwn(o,k))) usage();
      if (k === "json" || k === "local-development" || k === "latest") o[k] = true;
      else {
        if (i + 1 >= argv.length) usage();
        const value = argv[++i];
        o[k] = repeated && Object.hasOwn(o,k) ? [].concat(o[k],value) : value;
      }
    } else words.push(a);
  }
  const command = words.join(" ");
  if (Array.isArray(o.label) && !["search", "task list", "tasks list"].includes(command)) usage();
  if (Array.isArray(o.from) && command !== "task claim-ready") usage();
  if (o.from !== undefined && command === "task claim-ready") o.from = [].concat(o.from);
  return { o, words };
}
function commandOptions(o, allowed) {
  if (Object.keys(o).some((k) => !GLOBAL.includes(k) && !allowed.includes(k)))
    usage();
}
function exactOrigin(raw, dev = false) {
  try {
    const u = new URL(raw);
    if (
      u.origin !== raw ||
      u.username ||
      u.password ||
      u.pathname !== "/" ||
      u.search ||
      u.hash
    )
      config();
    if (u.protocol === "https:" && !dev) return u.origin;
    if (dev && u.protocol === "http:" && u.hostname === "127.0.0.1" && u.port)
      return u.origin;
  } catch (e) {
    if (e instanceof Failure) throw e;
  }
  config();
}
function secureAncestors(f, { privateParent = false } = {}) {
  if (
    !path.isAbsolute(f) ||
    path.normalize(f) !== f ||
    f === "/" ||
    f.includes("\0")
  )
    config();
  const uid = process.getuid();
  let d = path.dirname(f),
    first = true;
  while (true) {
    const st = fs.lstatSync(d);
    if (
      !st.isDirectory() ||
      st.isSymbolicLink() ||
      (st.uid !== 0 && st.uid !== uid) ||
      (st.mode & 0o022) !== 0
    )
      config();
    if (first && privateParent && (st.uid !== uid || (st.mode & 0o077) !== 0))
      config();
    if (d === "/") break;
    first = false;
    d = path.dirname(d);
  }
}
/** Secure exact owner file, final no-follow+inode recheck and bounded read. */
export function readProtected(f, cap = 8192) {
  try {
    secureAncestors(f);
    const before = fs.lstatSync(f);
    if (
      !before.isFile() ||
      before.isSymbolicLink() ||
      before.uid !== process.getuid() ||
      (before.mode & 0o077) !== 0 ||
      before.nlink !== 1 ||
      before.size < 1 ||
      before.size > cap
    )
      config();
    const fd = fs.openSync(
      f,
      fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK,
    );
    try {
      const after = fs.fstatSync(fd);
      if (
        after.ino !== before.ino ||
        after.dev !== before.dev ||
        after.uid !== before.uid ||
        after.nlink !== 1 ||
        (after.mode & 0o077) !== 0 ||
        !after.isFile() ||
        after.size > cap
      )
        config();
      const buf = Buffer.alloc(cap + 1);
      let n = 0;
      while (n <= cap) {
        const got = fs.readSync(fd, buf, n, cap + 1 - n, null);
        if (!got) break;
        n += got;
      }
      if (n > cap) config();
      return new TextDecoder("utf-8", { fatal: true }).decode(
        buf.subarray(0, n),
      );
    } finally {
      fs.closeSync(fd);
    }
  } catch (e) {
    if (e instanceof Failure) throw e;
    config();
  }
}
function parseCredential(raw) {
  try {
    const lines = raw.endsWith("\n")
      ? raw.slice(0, -1).split("\n")
      : raw.split("\n");
    if (
      lines.length !== 3 ||
      lines[0] !== "plasma-access-v1" ||
      !tokenFormat(lines[2])
    )
      config();
    return { server: lines[1], token: lines[2] };
  } catch (e) {
    if (e instanceof Failure) throw e;
    config();
  }
}
function readBounded(f, max, tooLarge) {
  const before = fs.lstatSync(f);
  if (!before.isFile() || before.isSymbolicLink()) usage();
  if (before.size > max) tooLarge();
  const fd = fs.openSync(
    f,
    fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK,
  );
  try {
    const st = fs.fstatSync(fd);
    if (!st.isFile() || st.ino !== before.ino || st.dev !== before.dev) usage();
    const b = Buffer.alloc(max + 1);
    let n = 0;
    for (;;) {
      const r = fs.readSync(fd, b, n, b.length - n, null);
      if (!r) break;
      n += r;
      if (n === b.length) tooLarge();
    }
    return b.subarray(0, n);
  } finally {
    fs.closeSync(fd);
  }
}
function readUtf8(f, max) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(readBounded(f, max, usage));
  } catch (e) {
    if (e instanceof Failure) throw e;
    usage();
  }
}
const readText = (f) => textValue(readUtf8(f, 40000));
function readUpload(f) {
  try {
    return readBounded(f, MAX_FILE, () => fail(64, "too_large", ERRORS.too_large[1]));
  } catch (e) {
    if (e instanceof Failure) throw e;
    usage();
  }
}
// A transfer request carries its own sealed ticket, never the bearer token. It
// may only go back to the server this credential belongs to.
async function transfer(origin, fetcher, request, method, body) {
  if (request.method !== method || request.url !== origin + "/mcp/files") protocol();
  let r;
  try {
    r = await fetcher(request.url, {
      method,
      headers: {
        ...request.headers,
        ...(body ? { "Content-Type": "application/octet-stream" } : {}),
      },
      ...(body ? { body } : {}),
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(TRANSFER_MS),
    });
  } catch {
    fail(75, "transport", "Transfer interrupted; the same command is safe to repeat.");
  }
  if (r.status === 200) return r;
  try {
    await r.body?.cancel();
  } catch {}
  if (r.status === 401) fail(77, "unauthorized", ERRORS.unauthorized[1]);
  if (r.status === 403) fail(77, "forbidden", ERRORS.forbidden[1]);
  if (r.status === 404) fail(66, "not_found", ERRORS.not_found[1]);
  if (r.status === 413) fail(64, "too_large", ERRORS.too_large[1]);
  if (r.status === 429) limited(r);
  if (r.status === 408 || r.status >= 500)
    fail(75, "unavailable", ERRORS.unavailable[1]);
  protocol();
}
// The server turns a request away by rate before reading it.
function limited(r) {
  const s = r.headers.get("retry-after") ?? "";
  fail(
    75,
    "rate_limited",
    "Too many requests. The server did not run this one; try again " +
      (/^[1-9][0-9]{0,3}$/.test(s) ? `in ${s} seconds.` : "later."),
  );
}
async function readAll(r, max) {
  const parts = [];
  let total = 0;
  try {
    for await (const chunk of r.body ?? []) {
      total += chunk.byteLength;
      if (total > max) break;
      parts.push(chunk);
    }
  } catch {
    fail(75, "transport", "Transfer interrupted; the same command is safe to repeat.");
  }
  if (total > max) protocol();
  return Buffer.concat(parts, total);
}
async function uploadFile(call, send, file, args) {
  const data = readUpload(file);
  const sha256 = createHash("sha256").update(data).digest("hex");
  const made = await call("board_attachment_upload_url", {
    ...args,
    size: data.length,
    sha256,
  });
  const r = await send(made.transfer, "PUT", data);
  let saved;
  try {
    saved = attachment(JSON.parse((await readAll(r, 65536)).toString("utf8")));
  } catch (e) {
    if (e instanceof Failure) throw e;
    protocol();
  }
  if (saved.id !== made.attachment_id || saved.size !== data.length) protocol();
  return { attachment: saved };
}
// Never replaces a file. The whole download is verified before any byte is
// written, so a failed or tampered transfer leaves nothing behind.
async function saveAttachment(call, send, attachmentId, output) {
  if (typeof output !== "string" || !output) usage();
  if (fs.existsSync(output))
    fail(64, "output_exists", "Output file already exists.");
  const made = await call("board_attachment_download_url", { id: attachmentId });
  if (made.attachment.id !== attachmentId || made.attachment.size > MAX_FILE) protocol();
  const all = await readAll(await send(made.transfer, "GET"), made.attachment.size);
  if (
    all.length !== made.attachment.size ||
    createHash("sha256").update(all).digest("hex") !== made.sha256
  )
    protocol();
  try {
    fs.writeFileSync(output, all, { flag: "wx", mode: 0o600 });
  } catch {
    fail(73, "output_failed", "Output file could not be written.");
  }
  return { attachment: made.attachment, sha256: made.sha256, output };
}
// Where an agent's host looks for skills. The directory may not exist yet.
function saveGuide(guide, output) {
  if (!output) usage();
  try {
    fs.mkdirSync(path.dirname(output), { recursive: true });
    fs.writeFileSync(output, guide, { flag: "wx" });
  } catch (e) {
    if (e.code === "EEXIST") fail(64, "output_exists", "Output file already exists.");
    fail(73, "output_failed", "Output file could not be written.");
  }
  return { output };
}
function textOption(o) {
  if ((o.text === undefined) === (o["file-text"] === undefined)) usage();
  return o.text !== undefined ? textValue(o.text) : readText(o["file-text"]);
}
const workspace = (v) => {
  const x = obj(v);
  keys(x, ["id", "slug", "name", "created_ms"]);
  return {
    id: str(x.id),
    slug: str(x.slug),
    name: str(x.name),
    created_ms: int(x.created_ms),
  };
};
const channel = (v) => {
  const x = obj(v);
  keys(x, ["id", "path", "visibility", "created_ms"]);
  return {
    id: str(x.id),
    path: str(x.path),
    visibility: str(x.visibility),
    created_ms: int(x.created_ms),
  };
};
const attachment = (v) => {
  const x = obj(v);
  keys(x, ["id", "name", "type", "size"]);
  return { id: str(x.id), name: str(x.name), type: str(x.type), size: int(x.size) };
};
const transferRequest = (v) => {
  const x = obj(v);
  keys(x, ["method", "url", "headers", "expires_ms"]);
  keys(obj(x.headers), ["X-Board-Transfer"]);
  const ticket = str(x.headers["X-Board-Transfer"]);
  if (!/^[A-Za-z0-9_-]{1,5500}$/.test(ticket)) protocol();
  return { method: str(x.method), url: str(x.url), headers: { "X-Board-Transfer": ticket }, expires_ms: int(x.expires_ms) };
};
// Keep JSON data as data, never evaluate a returned definition or code fence.
const schemaIdPattern = /^([a-z][a-z0-9._-]{0,79})@([1-9][0-9]{0,4})$/;
const structuredBlock = (v) => {
  const x = obj(v); keys(x,["schema","version","data"]);
  if (!schemaIdPattern.test(`${str(x.schema)}@${int(x.version)}`)) protocol();
  return {schema:x.schema,version:x.version,data:obj(x.data)};
};
const schemaView = (v) => {
  const x = obj(v); keys(x,["id","name","version","description","schema","builtIn","by","at"]);
  if (!schemaIdPattern.test(str(x.id)) || x.id !== `${str(x.name)}@${int(x.version)}`) protocol();
  const builtIn=bool(x.builtIn), by=nullable(x.by,str), at=nullable(x.at,str);
  if (builtIn ? (by!==null || at!==null) : (!by || !at || !Number.isFinite(Date.parse(at)))) protocol();
  return {id:x.id,name:x.name,version:x.version,description:nullable(x.description,str),schema:obj(x.schema),builtIn,by,at};
};
const message = (v) => {
  const x = obj(v);
  keys(x, [
    "reactions",
    "reactions_more",
    "attachments",
    "id",
    "channel",
    "thread_id",
    "root_id",
    "reply_to_id",
    "actor_id",
    "on_behalf_of",
    "text",
    "deleted",
    "created_ms",
    "revision",
    "version",
    "labels",
    ...(Object.hasOwn(x,"blocks") ? ["blocks"] : []),
  ]);
  return {
    id: str(x.id),
    channel: str(x.channel),
    thread_id: str(x.thread_id),
    root_id: nullable(x.root_id, str),
    reply_to_id: nullable(x.reply_to_id, str),
    actor_id: str(x.actor_id),
    on_behalf_of: nullable(x.on_behalf_of, str),
    text: str(x.text),
    deleted: bool(x.deleted),
    created_ms: int(x.created_ms),
    revision: int(x.revision),
    version: int(x.version),
    reactions: arr(x.reactions, (r) => {
      keys(obj(r), ["emoji", "actor_id"]);
      return { emoji: str(r.emoji), actor_id: str(r.actor_id) };
    }),
    reactions_more: bool(x.reactions_more),
    attachments: arr(x.attachments, attachment),
    labels: arr(x.labels, label, 500),
    blocks: Object.hasOwn(x,"blocks") ? arr(x.blocks, structuredBlock, 500) : [],
  };
};
const label = (v) => {
  const x = obj(v);
  keys(x, ["key", "value"]);
  return { key: str(x.key), value: str(x.value) };
};
const follow = (v) => {
  const x = obj(v);
  keys(x, ["kind", "channel", "thread", "followed_ms"]);
  return { kind: str(x.kind), channel: str(x.channel), thread: nullable(x.thread, str), followed_ms: int(x.followed_ms) };
};
const claim = (v) => {
  const x = obj(v);
  keys(x, ["actor", "until_ms"]);
  return { actor: str(x.actor), until_ms: int(x.until_ms) };
};
const task = (v) => {
  const x = obj(v);
  keys(x, [
    "id",
    "channel",
    "channel_id",
    "owner",
    "by",
    "assigned",
    "needs",
    "state",
    "epoch",
    "claim",
    "blocked",
    "result",
    "reason",
    "version",
    "revision",
    "created_ms",
    "text",
  ]);
  return {
    id: str(x.id),
    channel: str(x.channel),
    channel_id: str(x.channel_id),
    owner: str(x.owner),
    by: str(x.by),
    assigned: nullable(x.assigned, str),
    needs: arr(x.needs, str, 512),
    state: str(x.state),
    epoch: int(x.epoch),
    claim: nullable(x.claim, claim),
    blocked: nullable(x.blocked, str),
    result: nullable(x.result, str),
    reason: nullable(x.reason, str),
    version: int(x.version),
    revision: int(x.revision),
    created_ms: int(x.created_ms),
    text: str(x.text),
  };
};
const next = (v) => (v === null ? null : str(v));
const SHAPE = {
  board_guide: [[], [], ["guide"]],
  board_schemas_list: [[], [], ["schemas"]],
  board_schema_get: [["id"], ["id"], ["schema"]],
  board_schema_create: [["name","version","description","schema"], ["name","version","schema"], ["schema","created"]],
  board_search: [
    ["query", "channel", "by", "mentions", "from", "re", "label", "labels", "limit", "cursor", "after"],
    [],
    ["messages", "nextCursor", "cursor"],
  ],
  board_tasks_list: [
    ["channel", "state", "label", "owner", "by", "for", "needs", "latest", "limit", "cursor"],
    [],
    ["tasks", "nextCursor"],
  ],
  board_actors_list: [["channel","prefix","limit","cursor"], ["channel"], ["actors","nextCursor"]],
  board_events_replay: [["start", "cursor", "kind", "limit"], [], ["events", "cursor"]],
  board_inbox_list: [["state", "label", "limit", "cursor"], [], ["items", "nextCursor"]],
  board_inbox_read: [["id", "version"], ["id", "version"], ["item"]],
  board_inbox_mark: [["id", "unread"], ["id"], ["item"]],
  board_inbox_add: [["id"], ["id"], ["item"]],
  board_inbox_remove: [["id"], ["id"], ["changed"]],
  board_inbox_snooze: [["id", "until"], ["id", "until"], ["item"]],
  board_inbox_unsnooze: [["id"], ["id"], ["item"]],
  board_follow: [["channel", "thread"], [], ["changed"]],
  board_unfollow: [["channel", "thread"], [], ["changed"]],
  board_follows_list: [["limit", "cursor"], [], ["follows", "nextCursor"]],
  board_label: [["id", "set", "unset", "if"], ["id"], ["message_id", "changed", "revision", "version"]],
  board_task_create_many: [["channel", "tasks", "idempotencyKey"], ["channel", "tasks", "idempotencyKey"], ["tasks", "replayed"]],
  board_task_create: [
    ["channel", "text", "idempotencyKey", "assigned", "needs", "attachments"],
    ["channel", "text", "idempotencyKey"],
    ["task", "replayed"],
  ],
  board_attachment_upload: [["channel", "name", "mediaType", "data"], ["channel", "name", "data"], ["attachment"]],
  board_attachment_get: [["id", "offset"], ["id"], ["attachment", "offset", "data", "sha256", "nextOffset"]],
  board_attachment_upload_url: [["channel", "name", "mediaType", "size", "sha256"], ["channel", "name", "size", "sha256"], ["attachment_id", "transfer"]],
  board_attachment_download_url: [["id"], ["id"], ["attachment", "sha256", "transfer"]],
  board_message_edit: [["id", "text", "revision"], ["id", "text", "revision"], ["message_id", "changed", "revision", "version"]],
  board_message_delete: [["id", "revision"], ["id", "revision"], ["message_id", "changed", "revision", "version"]],
  board_react: [["id", "emoji"], ["id", "emoji"], ["message_id", "changed", "revision", "version"]],
  board_unreact: [["id", "emoji"], ["id", "emoji"], ["message_id", "changed", "revision", "version"]],
  board_task_cancel: [["id", "reason"], ["id", "reason"], ["task"]],
  board_task_unblock: [["id"], ["id"], ["task"]],
  board_task_reopen: [["id"], ["id"], ["task"]],
  board_task_assign: [["id", "assigned"], ["id"], ["task"]],
  board_task_needs: [["id", "needs"], ["id", "needs"], ["task"]],
  board_task_claim_ready: [["channel", "label", "from", "lease", "token"], [], ["claim"]],
  board_workspace_get: [[], [], ["workspace"]],
  board_channels_list: [["limit", "cursor"], [], ["channels", "nextCursor"]],
  board_channel_messages: [
    ["channel", "label", "limit", "cursor"],
    ["channel"],
    ["messages", "nextCursor"],
  ],
  board_thread_get: [
    ["id", "limit", "cursor", "after"],
    ["id"],
    ["root", "replies", "nextCursor"],
  ],
  board_post: [
    ["channel", "text", "idempotencyKey", "attachments", "labels"],
    ["channel", "text"],
    ["message_id", "replayed"],
  ],
  board_reply: [
    ["parent", "text", "after", "idempotencyKey", "attachments", "labels"],
    ["parent", "text"],
    ["message_id", "replayed"],
  ],
  board_task_get: [["id"], ["id"], ["task"]],
  board_task_claim: [
    ["id", "lease", "token"],
    ["id"],
    ["task", "token", "epoch"],
  ],
  board_task_renew: [
    ["id", "epoch", "token", "lease"],
    ["id", "epoch", "token"],
    ["task"],
  ],
  board_task_release: [
    ["id", "epoch", "token"],
    ["id", "epoch", "token"],
    ["task"],
  ],
  board_task_complete: [
    ["id", "epoch", "token", "result"],
    ["id", "epoch", "token"],
    ["task"],
  ],
  board_task_fail: [
    ["id", "epoch", "token", "reason"],
    ["id", "epoch", "token", "reason"],
    ["task"],
  ],
  board_task_block: [
    ["id", "epoch", "token", "reason", "kind"],
    ["id", "epoch", "token", "reason"],
    ["task"],
  ],
};
function catalog(c) {
  const list = c.tools;
  if (
    c.cacheScope !== "private" ||
    c.ttlMs !== 0 ||
    c.nextCursor !== undefined ||
    !Array.isArray(list)
  )
    protocol();
  const m = new Map();
  for (const t of list) {
    if (typeof t.name !== "string" || !t.name || m.has(t.name)) protocol();
    // Preserve the server's discovery result. Only typed tools may be invoked.
    if (!Object.hasOwn(SHAPE, t.name)) {
      m.set(t.name, null);
      continue;
    }
    const sh = SHAPE[t.name];
    if (
      t.annotations?.readOnlyHint !==
      (READ.includes(t.name) ||
        TASK_READ.includes(t.name) ||
        ["board_guide", "board_tasks_list", "board_search", "board_inbox_list", "board_follows_list", "board_events_replay", "board_actors_list", "board_attachment_get", "board_attachment_download_url"].includes(t.name))
    )
      protocol();
    for (const [schema, fields, required] of [
      [t.inputSchema, sh[0], sh[1]],
      [t.outputSchema, sh[2], sh[2]],
    ]) {
      if (schema?.type !== "object" || schema.additionalProperties !== false)
        protocol();
      keys(obj(schema.properties), fields);
      if (
        !Array.isArray(schema.required) ||
        schema.required.length !== required.length ||
        required.some((k) => !schema.required.includes(k))
      )
        protocol();
    }
    m.set(t.name, t);
  }
  if (READ.some((n) => !m.has(n)))
    fail(77, "forbidden", "Credential lacks required workspace read scope.");
  for (const group of [WRITE, TASK_WORK])
    if (group.some((n) => m.has(n)) && !group.every((n) => m.has(n)))
      protocol();
  if (TASK_WORK.some((n) => m.has(n)) && !m.has("board_task_get")) protocol();
  return m;
}
function notification(v) {
  const x = obj(v);
  keys(x, ["id", "root", "reasons", "unread_from", "unread_count", "unread_task", "snoozed_until_ms", "at_ms", "version", "reply"]);
  nullable(x.reply, str); nullable(x.snoozed_until_ms, int);
  str(x.id); str(x.root); arr(x.reasons, str);
  nullable(x.unread_from, str); nullable(x.unread_task, str);
  int(x.unread_count); int(x.at_ms); int(x.version);
  return x;
}
function eventEnvelope(v) {
  const x = obj(v);
  keys(x, ["schemaVersion", "id", "kind", "workspaceId", "channelId", "actorId", "occurredAt", "subject", "data"]);
  if (x.schemaVersion !== 1) protocol();
  for (const k of ["id", "kind", "workspaceId", "channelId", "actorId", "occurredAt"]) str(x[k]);
  keys(obj(x.subject), ["type", "id"]);
  str(x.subject.id);
  if (!x.kind.startsWith(str(x.subject.type) + ".")) protocol();
  const data = obj(x.data);
  int(data.version);
  if (x.subject.type === "message") {
    str(data.rootId);
    if (x.kind === "message.created") {
      keys(data, ["rootId", "version", "parentId"]);
      nullable(data.parentId, str);
    } else if (["message.reaction.changed", "message.label.changed"].includes(x.kind)) {
      keys(data, ["rootId", "version"]);
    } else {
      keys(data, ["rootId", "version", "revision"]);
      int(data.revision);
    }
  } else if (x.subject.type === "task") {
    keys(data, ["state", "version"]);
    str(data.state);
  } else if (x.subject.type === "inbox") keys(data, ["version"]);
  else protocol();
  return x;
}
function decode(name, value) {
  const x = obj(value);
  keys(x, SHAPE[name][2]);
  switch (name) {
    case "board_guide":
      return { guide: str(x.guide) };
    case "board_schemas_list": return {schemas:arr(x.schemas,schemaView,502)};
    case "board_schema_get": return {schema:schemaView(x.schema)};
    case "board_schema_create": return {schema:schemaView(x.schema),created:bool(x.created)};
    case "board_workspace_get":
      return { workspace: workspace(x.workspace) };
    case "board_channels_list":
      return {
        channels: arr(x.channels, channel),
        nextCursor: next(x.nextCursor),
      };
    case "board_actors_list":
      return {actors: arr(x.actors, a => {
        keys(obj(a),["id","kind","handle","name"]);
        return {id:str(a.id),kind:str(a.kind),handle:str(a.handle),name:str(a.name)};
      }),nextCursor:next(x.nextCursor)};
    case "board_events_replay":
      if (!str(x.cursor)) protocol();
      return {events: arr(x.events, eventEnvelope), cursor: x.cursor};
    case "board_inbox_list":
      return {items: arr(x.items, notification), nextCursor: next(x.nextCursor)};
    case "board_inbox_read":
    case "board_inbox_mark":
    case "board_inbox_add":
    case "board_inbox_snooze":
    case "board_inbox_unsnooze":
      return {item: notification(x.item)};
    case "board_inbox_remove":
    case "board_follow":
    case "board_unfollow":
      return {changed: bool(x.changed)};
    case "board_follows_list":
      return {follows: arr(x.follows, follow), nextCursor: next(x.nextCursor)};
    case "board_task_create_many":
      return {tasks: arr(x.tasks, t => {
        keys(obj(t), ["id", "state"]);
        return {id: str(t.id), state: str(t.state)};
      }, 100), replayed: bool(x.replayed)};
    case "board_tasks_list":
      return { tasks: arr(x.tasks, task), nextCursor: next(x.nextCursor) };
    case "board_task_claim_ready":
      return nullable(x.claim, (v) => decode("board_task_claim", v));
    case "board_search":
      return { messages: arr(x.messages, message), nextCursor: next(x.nextCursor), cursor: str(x.cursor) };
    case "board_channel_messages":
      return {
        messages: arr(x.messages, message),
        nextCursor: next(x.nextCursor),
      };
    case "board_thread_get":
      return {
        root: message(x.root),
        replies: arr(x.replies, message),
        nextCursor: next(x.nextCursor),
      };
    case "board_post":
    case "board_reply":
      return { message_id: str(x.message_id), replayed: bool(x.replayed) };
    case "board_task_create":
      return { task: task(x.task), replayed: bool(x.replayed) };
    case "board_attachment_upload":
      return { attachment: attachment(x.attachment) };
    case "board_attachment_upload_url":
      return { attachment_id: str(x.attachment_id), transfer: transferRequest(x.transfer) };
    case "board_attachment_download_url":
      return { attachment: attachment(x.attachment), sha256: str(x.sha256), transfer: transferRequest(x.transfer) };
    case "board_attachment_get":
      return {
        attachment: attachment(x.attachment),
        offset: int(x.offset),
        data: str(x.data),
        sha256: str(x.sha256),
        nextOffset: nullable(x.nextOffset, int),
      };
    case "board_message_edit":
    case "board_message_delete":
    case "board_react":
    case "board_unreact":
    case "board_label":
      return {
        message_id: str(x.message_id),
        changed: bool(x.changed),
        revision: int(x.revision),
        version: int(x.version),
      };
    case "board_task_cancel":
    case "board_task_unblock":
    case "board_task_reopen":
    case "board_task_assign":
    case "board_task_needs":
    case "board_task_get":
    case "board_task_renew":
    case "board_task_release":
    case "board_task_complete":
    case "board_task_fail":
    case "board_task_block":
      return { task: task(x.task) };
    case "board_task_claim":
      return { task: task(x.task), token: str(x.token), epoch: int(x.epoch) };
    default:
      protocol();
  }
}
function nativeChallenge(r, origin) {
  return (
    /^Bearer\b/i.test(r.headers.get("www-authenticate") ?? "") &&
    (r.headers.get("www-authenticate") ?? "").includes(
      `resource_metadata="${origin}/.well-known/oauth-protected-resource/mcp"`,
    )
  );
}
async function boundedResponse(r) {
  if (
    r.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !==
      "application/json" ||
    r.headers.has("mcp-session-id")
  )
    protocol();
  const n = r.headers.get("content-length");
  if (n !== null && (!/^\d+$/.test(n) || Number(n) > CAP)) protocol();
  if (!r.body) protocol();
  const reader = r.body.getReader(),
    chunks = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > CAP) {
        await reader.cancel();
        protocol();
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const b = Buffer.concat(chunks, total);
  try {
    new TextDecoder("utf-8", { fatal: true }).decode(b);
  } catch {
    protocol();
  }
  const h = new Headers(r.headers);
  h.delete("content-encoding");
  h.set("content-length", String(total));
  return new Response(b, { status: 200, headers: h });
}
async function withNetwork(origin, token, run, fetcher = fetch) {
  const target = origin + "/mcp";
  let saved;
  const signal = AbortSignal.timeout(35000);
  const client = new Client(
    { name: "Plasma native CLI", version: "0.1.0" },
    {
      capabilities: {},
      logger: {},
      versionNegotiation: { mode: { pin: VERSION }, probe: { maxRetries: 0 } },
      defaultCacheTtlMs: 0,
      listMaxPages: 64,
      inputRequired: { maxRounds: 0 },
    },
  );
  const secure = async (url, init) => {
    try {
      if (
        String(url) !== target ||
        init?.method !== "POST" ||
        typeof init.body !== "string" ||
        Buffer.byteLength(init.body) > MAX_REQUEST
      )
        protocol();
      const h = new Headers(init.headers);
      h.set("Authorization", "Bearer " + token);
      if (h.has("mcp-session-id")) protocol();
      const combined = init.signal
        ? AbortSignal.any([signal, init.signal])
        : signal;
      const r = await fetcher(target, {
        ...init,
        headers: h,
        redirect: "manual",
        cache: "no-store",
        signal: combined,
      });
      if (r.status !== 200) {
        try {
          await r.body?.cancel();
        } catch {}
        if (r.status === 401 && nativeChallenge(r, origin))
          fail(77, "unauthorized", "Credential rejected or expired.");
        if (r.status === 403) fail(77, "forbidden", "Access denied.");
        if (r.status === 429) limited(r);
        if (r.status >= 500)
          fail(
            75,
            "unavailable",
            "Server unavailable; verify mutation outcome before retry.",
          );
        if (r.status >= 300 && r.status < 400)
          fail(
            75,
            "redirect_refused",
            "Redirect refused; no credential forwarded.",
          );
        protocol();
      }
      return await boundedResponse(r);
    } catch (e) {
      saved =
        e instanceof Failure
          ? e
          : new Failure(
              75,
              "transport",
              "Transport unavailable; verify mutation outcome before retry.",
            );
      throw saved;
    }
  };
  const transport = new StreamableHTTPClientTransport(new URL(target), {
    protocolVersion: VERSION,
    requestInit: { redirect: "manual" },
    fetch: secure,
    onInsufficientScope: "throw",
  });
  try {
    await client.connect(transport, {
      signal,
      timeout: 10000,
      maxTotalTimeout: 15000,
    });
    const d = client.getDiscoverResult();
    if (
      !d ||
      d.resultType !== "complete" ||
      d.cacheScope !== "private" ||
      d.ttlMs !== 0 ||
      !d.supportedVersions.includes(VERSION) ||
      !d.capabilities?.tools
    )
      protocol();
    const entries = [],
      cursors = new Set();
    let cursor;
    do {
      const page = await client.listTools(cursor ? { cursor } : undefined, {
        signal,
        cacheMode: "bypass",
        timeout: 10000,
      });
      if (
        page.cacheScope !== "private" ||
        page.ttlMs !== 0 ||
        !Array.isArray(page.tools)
      )
        protocol();
      entries.push(...page.tools);
      if (entries.length > 4096) protocol();
      cursor = page.nextCursor;
      if (cursor !== undefined) {
        if (
          typeof cursor !== "string" ||
          !cursor ||
          cursors.has(cursor) ||
          cursors.size >= 63
        )
          protocol();
        cursors.add(cursor);
      }
    } while (cursor !== undefined);
    const tools = catalog({ tools: entries, cacheScope: "private", ttlMs: 0 });
    const call = async (name, args) => {
      const toolDefinition = tools.get(name);
      if (!toolDefinition)
        fail(77, "forbidden", "Credential does not authorize this operation.");
      let r;
      try {
        r = await client.callTool(
          { name, arguments: args },
          {
            signal,
            timeout: 15000,
            maxTotalTimeout: 15000,
            allowInputRequired: true,
            toolDefinition,
          },
        );
      } catch (e) {
        // The SDK wraps what the transport threw.
        throw saved ?? e;
      }
      if (
        (r.resultType !== undefined && r.resultType !== "complete") ||
        typeof r.isError !== "boolean" ||
        !Array.isArray(r.content) ||
        r.content.length !== 1 ||
        r.content[0]?.type !== "text" ||
        typeof r.content[0].text !== "string"
      )
        protocol();
      if (r.isError) {
        const e = ERRORS[r.content[0].text];
        if (e) fail(e[0], r.content[0].text, e[1]);
        protocol();
      }
      return decode(name, r.structuredContent);
    };
    return await run(call, tools);
  } catch (e) {
    if (saved) throw saved;
    if (e instanceof Failure) throw e;
    protocol();
  } finally {
    await client.close();
  }
}
// Lease proofs are never returned or passed in argv. Pending claim file is
// retained on unknown outcome; this initial CLI intentionally does not recover
// a pending claim without a confirmed epoch. Explicit operator reconciliation.
function privateProofPath(f) {
  try {
    secureAncestors(f, { privateParent: true });
  } catch (e) {
    if (e instanceof Failure) throw e;
    config();
  }
}
function atomicProof(f, value, { create = false } = {}) {
  privateProofPath(f);
  const tmp = f + ".tmp-" + randomBytes(12).toString("hex");
  let fd;
  try {
    fd = fs.openSync(
      tmp,
      fs.constants.O_WRONLY |
        fs.constants.O_CREAT |
        fs.constants.O_EXCL |
        fs.constants.O_NOFOLLOW,
      0o600,
    );
    fs.writeFileSync(fd, JSON.stringify(value) + "\n");
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = undefined;
    if (create) {
      fs.linkSync(tmp, f);
      fs.unlinkSync(tmp);
    } else {
      fs.renameSync(tmp, f);
    }
    const d = fs.openSync(
      path.dirname(f),
      fs.constants.O_RDONLY |
        fs.constants.O_DIRECTORY |
        fs.constants.O_NOFOLLOW,
    );
    try {
      fs.fsyncSync(d);
    } finally {
      fs.closeSync(d);
    }
  } catch (e) {
    if (fd !== undefined)
      try {
        fs.closeSync(fd);
      } catch {}
    try {
      fs.unlinkSync(tmp);
    } catch {}
    fail(
      75,
      "proof_store",
      "Protected proof store write failed; verify task outcome.",
    );
  }
}
function lockProof(f) {
  privateProofPath(f);
  const lock = f + ".lock";
  try {
    const fd = fs.openSync(
      lock,
      fs.constants.O_WRONLY |
        fs.constants.O_CREAT |
        fs.constants.O_EXCL |
        fs.constants.O_NOFOLLOW,
      0o600,
    );
    fs.closeSync(fd);
    return () => {
      try {
        fs.unlinkSync(lock);
      } catch {}
    };
  } catch {
    fail(
      75,
      "proof_busy",
      "Protected proof store locked; reconcile existing operation before retry.",
    );
  }
}
function proofBinding(origin, token, workspaceId, taskId) {
  return {
    version: 1,
    origin,
    credential_digest: createHash("sha256")
      .update("plasma-cli-lease\0" + token)
      .digest("hex"),
    workspace: workspaceId,
    id: taskId,
  };
}
function loadProof(f, binding) {
  let p;
  try {
    p = JSON.parse(readProtected(f));
  } catch {
    config();
  }
  if (
    !p ||
    Object.keys(p).length !== 8 ||
    Object.entries(binding).some(([k, v]) => p[k] !== v) ||
    !tokenFormat(p.token) ||
    !Number.isSafeInteger(p.epoch) ||
    p.epoch < 1 ||
    p.state !== "confirmed"
  )
    fail(
      75,
      "proof_unavailable",
      "No confirmed proof for this exact credential and task. Reconcile before retry.",
    );
  return p;
}
function proofTaskView(t) {
  return { task: t };
}
function removeProof(f) {
  fs.unlinkSync(f);
  const d = fs.openSync(
    path.dirname(f),
    fs.constants.O_RDONLY | fs.constants.O_DIRECTORY | fs.constants.O_NOFOLLOW,
  );
  try {
    fs.fsyncSync(d);
  } finally {
    fs.closeSync(d);
  }
}
function channelOption(o) {
  return o.channel === undefined ? {} : { channel: channelPath(o.channel) };
}
function taskChannelOption(o) {
  if (o.channel === undefined) return {};
  if (typeof o.channel !== "string") usage();
  const tree=o.channel.endsWith("/");
  return {channel: channelPath(tree ? o.channel.slice(0,-1) : o.channel)+(tree?"/":"")};
}
function fromOption(o) {
  if (o.from === undefined) return {};
  if(!Array.isArray(o.from)||!o.from.length||o.from.length>20||new Set(o.from).size!==o.from.length) usage();
  return {from:o.from.map(id)};
}
// Poll through authorized reads only. A timeout is distinct from an absent
// anchor or a request failure. The caller supplies its last observed ID.
function attachOption(o) {
  if (o.attach === undefined) return {};
  const attachments = prerequisites(o.attach);
  if (!attachments.length || attachments.length > 10) usage();
  return { attachments };
}
const json = (raw) => {
  try {
    return JSON.parse(raw);
  } catch {
    usage();
  }
};
function labelMap(raw, { absent = false } = {}) {
  const v = json(raw);
  if (!v || typeof v !== "object" || Array.isArray(v)) usage();
  const entries = Object.entries(v);
  if (
    !entries.length ||
    entries.length > (absent ? 16 : 64) ||
    entries.some(([k, x]) => !k || !(typeof x === "string" || (absent && x === null)))
  )
    usage();
  return v;
}
function labelKeys(raw) {
  const v = json(raw);
  if (!Array.isArray(v) || !v.length || v.length > 64) usage();
  return v.map(id);
}
const labelsOption = (o) =>
  o.labels === undefined ? {} : { labels: labelMap(o.labels) };
const labelOption = (o) => {
  if (o.label === undefined) return {};
  if (typeof o.label !== "string" || !o.label || o.label.length > 4096 || o.label.includes("\0")) usage();
  return { label: o.label };
};
// Only task list supports repeated AND labels; keep single-label commands strict.
function taskLabelOption(o) {
  if (!Array.isArray(o.label)) return labelOption(o);
  if (!o.label.length || o.label.length > 32) usage();
  return {label:o.label.map(label=>labelOption({label}).label)};
}
// A channel ending in / is the channel with everything under it.
function followTarget(o) {
  if ((o.channel === undefined) === (o.thread === undefined)) usage();
  if (o.thread !== undefined) return { thread: id(o.thread) };
  const whole = o.channel.endsWith("/");
  const channel = channelPath(whole ? o.channel.slice(0, -1) : o.channel);
  return { channel: whole ? channel + "/" : channel };
}
function prerequisites(raw) {
  let ids;
  try {
    ids = JSON.parse(raw);
  } catch {
    usage();
  }
  if (!Array.isArray(ids) || ids.length > 20 || new Set(ids).size !== ids.length)
    usage();
  return ids.map(id);
}
async function waitForReply(call, words, o) {
  commandOptions(o, ["after", "timeout"]);
  if (words.length !== 2) usage();
  const root = id(words[1]),
    after = id(o.after);
  const end = performance.now() + integer(o.timeout ?? "15", 1, 25) * 1000;
  let delay = 300;
  do {
    let cursor,
      found = false;
    const seen = new Set();
    do {
      const r = await call("board_thread_get", {
        id: root,
        limit: 50,
        ...(cursor ? { cursor } : {}),
      });
      if (r.root.id !== root) usage();
      if (!cursor) found = after === root;
      for (const m of r.replies) {
        if (found) return { reply: m, timedOut: false };
        found = m.id === after;
      }
      cursor = r.nextCursor;
      if (cursor && seen.has(cursor)) protocol();
      seen.add(cursor);
      if (performance.now() >= end && cursor)
        return { reply: null, timedOut: true };
    } while (cursor);
    if (!found) fail(66, "invalid_after", "The anchor is not in this thread.");
    const left = end - performance.now();
    if (left <= 0) break;
    await new Promise((resolve) => setTimeout(resolve, Math.min(delay, left)));
    delay = Math.min(delay * 2, 2000);
  } while (performance.now() < end);
  return { reply: null, timedOut: true };
}
async function taskWork(call, tools, o, words, credential, ws) {
  const op = words[1],
    ready = op === "claim-ready",
    taskId = ready ? null : id(words[2]);
  if (words.length !== (ready ? 2 : 3) || !o["proof-file"]) usage();
  const f = o["proof-file"];
  const binding = proofBinding(
    credential.server,
    credential.family ?? credential.token,
    ws,
    taskId,
  );
  const name = ready ? "board_task_claim_ready" : "board_task_" + op;
  if (!tools.has(name))
    fail(77, "forbidden", "Credential does not authorize task work.");
  const unlock = lockProof(f);
  try {
    if (op === "claim" || ready) {
      commandOptions(
        o,
        ready
          ? ["proof-file", "lease-seconds", "channel", "label", "from"]
          : ["proof-file", "lease-seconds"],
      );
      const selector = ready ? { ...taskChannelOption(o), ...labelOption(o), ...fromOption(o) } : { id: taskId };
      if (fs.existsSync(f))
        fail(
          75,
          "proof_exists",
          "Existing proof or pending claim; reconcile before retry.",
        );
      const lease =
        o["lease-seconds"] === undefined
          ? 900
          : integer(o["lease-seconds"], 30, 3600);
      const token = randomBytes(32).toString("base64url");
      atomicProof(
        f,
        { ...binding, token, epoch: 0, state: "pending" },
        { create: true },
      );
      let r;
      try {
        r = await call(name, { ...selector, lease, token });
      } catch (e) {
        // Refused before it ran, so no lease can exist for this proof.
        if (e instanceof Failure && e.error === "rate_limited") removeProof(f);
        throw e;
      }
      if (ready && r === null) {
        removeProof(f);
        return { task: null };
      }
      if (
        r.token !== token ||
        (!ready && r.task.id !== taskId) ||
        !r.task.id ||
        r.task.epoch !== r.epoch ||
        r.epoch < 1 ||
        r.task.state !== "claimed"
      )
        protocol();
      atomicProof(f, {
        ...binding,
        id: r.task.id,
        token,
        epoch: r.epoch,
        state: "confirmed",
      });
      return proofTaskView(r.task);
    }
    const p = loadProof(f, binding);
    const args = { id: taskId, epoch: p.epoch, token: p.token };
    if (op === "renew") {
      commandOptions(o, ["proof-file", "lease-seconds"]);
      if (o["lease-seconds"] !== undefined)
        args.lease = integer(o["lease-seconds"], 30, 3600);
    } else if (op === "complete") {
      commandOptions(o, ["proof-file", "result"]);
      if (o.result !== undefined) {
        if (!o.result.trim() || o.result.length > 1000) usage();
        args.result = o.result;
      }
    } else if (op === "release") {
      commandOptions(o, ["proof-file"]);
    } else if (op === "fail" || op === "block") {
      commandOptions(
        o,
        op === "block"
          ? ["proof-file", "reason", "kind"]
          : ["proof-file", "reason"],
      );
      if (
        typeof o.reason !== "string" ||
        !o.reason.trim() ||
        o.reason.length > 1000
      )
        usage();
      args.reason = o.reason;
      if (op === "block" && o.kind !== undefined) {
        if (!o.kind.trim() || o.kind.length > 1000) usage();
        args.kind = o.kind;
      }
    } else unsupported();
    const r = await call(name, args);
    if (r.task.id !== taskId || r.task.epoch !== p.epoch) protocol();
    if (op !== "renew") {
      // retain confirmed file on error/unknown; remove only known successful terminal transition
      removeProof(f);
    }
    return proofTaskView(r.task);
  } finally {
    unlock();
  }
}
// Access-only v1 files remain bound to their exact bearer. A v2 file gets
// a random local identity once, at login. Preserve it only on a successful
// same-issuer, same-client, same-scope refresh response.
function loadSession(o) {
  const raw = readProtected(o["credential-file"]);
  let session;
  if (raw.startsWith("{")) {
    try {
      session = JSON.parse(raw);
    } catch {
      config();
    }
    if (
      session?.version !== 2 ||
      !tokenFormat(session.token) ||
      !tokenFormat(session.refresh) ||
      !tokenFormat(session.family) ||
      !Number.isSafeInteger(session.expires) ||
      typeof session.client !== "string" ||
      !session.client ||
      typeof session.scope !== "string"
    )
      config();
  } else session = parseCredential(raw);
  session.server = exactOrigin(session.server, o["local-development"] === true);
  if (
    (o.server !== undefined || o["local-development"]) &&
    o.server !== session.server
  )
    config();
  return session;
}
async function oauthRequest(fetcher, url, params, registration = false) {
  let r;
  try {
    r = await fetcher(url, {
      method: params ? "POST" : "GET",
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
      headers: { Accept: "application/json", ...(registration ? {"Content-Type":"application/json"} : {}) },
      ...(params ? { body: registration ? JSON.stringify(params) : new URLSearchParams(params) } : {}),
    });
  } catch {
    fail(
      75,
      "oauth_transport",
      "OAuth transport failed. Check authorization before retrying.",
    );
  }
  if (r.status !== (registration ? 201 : 200)) {
    await r.body?.cancel();
    fail(
      r.status >= 500 ? 75 : 77,
      "oauth_rejected",
      "OAuth request rejected or unavailable.",
    );
  }
  if (params?.token_type_hint) {
    await r.body?.cancel();
    return;
  }
  try {
    return await (await boundedResponse(r)).json();
  } catch {
    protocol();
  }
}
async function authorizationMetadata(fetcher, origin) {
  const m = await oauthRequest(
    fetcher,
    origin + "/.well-known/oauth-authorization-server",
  );
  if (
    m?.issuer !== origin ||
    m.authorization_response_iss_parameter_supported !== true ||
    !Array.isArray(m.code_challenge_methods_supported) ||
    !m.code_challenge_methods_supported.includes("S256") ||
    !Array.isArray(m.scopes_supported)
  )
    protocol();
  for (const name of [
    "authorization_endpoint",
    "token_endpoint",
    "revocation_endpoint",
    ...(m.registration_endpoint !== undefined ? ["registration_endpoint"] : []),
  ]) {
    let u;
    try {
      u = new URL(m[name]);
    } catch {
      protocol();
    }
    if (u.origin !== origin || u.username || u.password || u.hash || u.search)
      protocol();
  }
  return m;
}
function consentCode(redirect, origin, state, ready) {
  return new Promise((resolve, reject) => {
    const stop = (err, code) => {
      clearTimeout(timer);
      server.close();
      server.closeAllConnections();
      if (err) reject(err);
      else resolve(code);
    };
    const server = createServer({ maxHeaderSize: 8192 }, (req, res) => {
      res.setHeader("Content-Type", "text/plain; charset=utf-8");
      res.setHeader("Cache-Control", "no-store");
      res.setHeader("Referrer-Policy", "no-referrer");
      let u;
      try {
        u = new URL(req.url, redirect);
      } catch {
        res.writeHead(400).end();
        return;
      }
      const q = u.searchParams;
      if (
        req.method !== "GET" ||
        req.headers.host !== redirect.host ||
        u.origin !== redirect.origin ||
        u.pathname !== redirect.pathname ||
        q.getAll("state").length !== 1 ||
        q.get("state") !== state ||
        q.getAll("iss").length !== 1 ||
        q.get("iss") !== origin
      ) {
        res.writeHead(400).end("Invalid callback.");
        return;
      }
      const code = q.get("code");
      if (q.has("error") || q.getAll("code").length !== 1 || !code) {
        res.end("Authorization declined.", () =>
          stop(new Failure(77, "denied", "Authorization declined.")),
        );
        return;
      }
      res.end("Return to the Plasma CLI to check the result.", () =>
        stop(null, code),
      );
    });
    const timer = setTimeout(
      () => stop(new Failure(75, "timeout", "Authorization timed out.")),
      180000,
    );
    server.once("error", () =>
      stop(
        new Failure(
          75,
          "callback",
          "Cannot bind the registered callback port.",
        ),
      ),
    );
    server.listen(Number(redirect.port), "127.0.0.1", async () => {
      try {
        redirect.port = String(server.address().port);
        await ready();
      } catch (error) {
        stop(error);
      }
    });
  });
}
function scopeSet(raw) {
  if (typeof raw !== "string" || !raw.trim()) protocol();
  return [...new Set(raw.trim().split(/\s+/))].sort().join(" ");
}
function rotated(session, result) {
  if (
    !tokenFormat(result?.access_token) ||
    !tokenFormat(result.refresh_token) ||
    result.token_type?.toLowerCase() !== "bearer" ||
    result.refresh_token === session.refresh ||
    !Number.isSafeInteger(result.expires_in) ||
    result.expires_in < 1 ||
    scopeSet(result.scope) !== session.scope
  )
    protocol();
  return {
    ...session,
    token: result.access_token,
    refresh: result.refresh_token,
    expires: Date.now() + 1000 * result.expires_in,
  };
}
async function login(o, fetcher, notify) {
  commandOptions(o, ["client-id", "redirect-uri", "scope"]);
  if (!o.server || o.workspace || (o["client-id"] !== undefined) !== (o["redirect-uri"] !== undefined)) usage();
  const origin = exactOrigin(o.server, o["local-development"] === true);
  let client = o["client-id"] === undefined ? undefined : id(o["client-id"]);
  const scope = scopeSet(o.scope ?? "board:read");
  const file = o["credential-file"];
  const callback = o["redirect-uri"] ?? "http://127.0.0.1:0/callback";
  let redirect;
  try {
    redirect = new URL(callback);
  } catch {
    usage();
  }
  if (redirect.protocol !== "http:" || redirect.hostname !== "127.0.0.1" ||
      !redirect.port || (client && redirect.port === "0") || redirect.username ||
      redirect.password || redirect.search || redirect.hash || redirect.href !== callback) usage();
  const unlock = lockProof(file);
  try {
    if (fs.existsSync(file))
      fail(73, "exists", "Credential file already exists.");
    const meta = await authorizationMetadata(fetcher, origin);
    if (!scope.split(" ").every((s) => meta.scopes_supported.includes(s)))
      unsupported();
    const verifier = randomBytes(48).toString("base64url");
    const state = randomBytes(32).toString("base64url");
    let common;
    const code = await consentCode(redirect, origin, state, async () => {
      if (!client) {
        if (!meta.registration_endpoint)
          fail(69, "registration_unavailable", "This server requires a registered client ID and redirect URI.");
        const registration = await oauthRequest(fetcher, meta.registration_endpoint, {
          client_name: "Plasma CLI",
          redirect_uris: [redirect.href],
          token_endpoint_auth_method: "none",
          grant_types: ["authorization_code", "refresh_token"],
          response_types: ["code"],
          scope,
        }, true);
        if (!registration || typeof registration.client_id !== "string" ||
            !/^[A-Za-z0-9._~-]{1,2048}$/.test(registration.client_id) ||
            registration.client_secret !== undefined || registration.token_endpoint_auth_method !== "none" ||
            !Array.isArray(registration.redirect_uris) || registration.redirect_uris.length !== 1 ||
            registration.redirect_uris[0] !== redirect.href || scopeSet(registration.scope) !== scope)
          protocol();
        client = registration.client_id;
      }
      common = {client_id:client, redirect_uri:redirect.href, resource:origin + "/mcp"};
      const auth = new URL(meta.authorization_endpoint);
      auth.search = new URLSearchParams({
        ...common,
        response_type: "code",
        scope,
        state,
        code_challenge_method: "S256",
        code_challenge: createHash("sha256").update(verifier).digest("base64url"),
      });
      notify(auth.href);
    });
    const tokens = await oauthRequest(fetcher, meta.token_endpoint, {
      ...common,
      grant_type: "authorization_code",
      code,
      code_verifier: verifier,
    });
    const session = rotated(
      {
        version: 2,
        server: origin,
        client,
        scope,
        family: randomBytes(32).toString("base64url"),
      },
      tokens,
    );
    atomicProof(file, session, { create: true });
    return { loggedIn: true, server: origin, scope, expires: session.expires };
  } finally {
    unlock();
  }
}
async function updateSession(o, fetcher, operation) {
  const file = o["credential-file"],
    unlock = lockProof(file);
  try {
    const session = loadSession(o);
    if (session.version !== 2) unsupported();
    if (operation === "auto" && session.expires > Date.now() + 60000)
      return session;
    const meta = await authorizationMetadata(fetcher, session.server);
    if (operation === "logout") {
      await oauthRequest(fetcher, meta.revocation_endpoint, {
        client_id: session.client,
        token: session.refresh,
        token_type_hint: "refresh_token",
      });
      removeProof(file);
      return { loggedOut: true };
    }
    // Rotating refresh tokens are single-use. A lost response must never
    // cause a second exchange that revokes the family.
    if (session.refreshPending) config();
    atomicProof(file, { ...session, refreshPending: true });
    const tokens = await oauthRequest(fetcher, meta.token_endpoint, {
      grant_type: "refresh_token",
      client_id: session.client,
      refresh_token: session.refresh,
      resource: session.server + "/mcp",
    });
    const next = rotated(session, tokens);
    atomicProof(file, next);
    return next;
  } finally {
    unlock();
  }
}

export async function execute(
  argv,
  {
    fetcher = fetch,
    notify = (url) =>
      process.stderr.write(
        "Open this Plasma authorization URL in your browser:\n" + url + "\n",
      ),
  } = {},
) {
  const { o, words } = parse(argv);
  const command = words.join(" ");
  if (!words.length) usage();
  if (words[0] === "thread" && words[1] === "show" && o.after !== undefined && o.cursor !== undefined) usage();
  if (words[0] === "file" && !["upload", "get"].includes(words[1])) unsupported();
  if (!o["credential-file"]) config();
  if (command === "login") return login(o, fetcher, notify);
  if (command === "logout" || command === "refresh") {
    commandOptions(o, []);
    if (o.workspace) usage();
    const result = await updateSession(o, fetcher, command);
    return command === "refresh"
      ? { refreshed: true, expires: result.expires }
      : result;
  }
  let credential = loadSession(o);
  if (credential.refreshPending)
    fail(77, "refresh_unknown", "Refresh outcome unknown. Revoke the grant and log in again.");
  if (credential.version === 2 && credential.expires <= Date.now() + 60000)
    credential = await updateSession(o, fetcher, "auto");
  const send = (request, method, body) =>
    transfer(credential.server, fetcher, request, method, body);
  const result = await withNetwork(
    credential.server,
    credential.token,
    async (call, tools) => {
      let selected;
      const workspaceRead = async () =>
        (selected ??= (await call("board_workspace_get", {})).workspace);
      if (
        o.workspace !== undefined &&
        id(o.workspace) !== (await workspaceRead()).id
      )
        fail(66, "not_found", "Workspace not found or not visible.");
      if (command === "status") {
        commandOptions(o, []);
        return { workspace: await workspaceRead(), tools: [...tools.keys()] };
      }
      if (command === "guide") {
        commandOptions(o, ["output"]);
        const r = await call("board_guide", {});
        return o.output === undefined ? r : saveGuide(r.guide, o.output);
      }
      if (command === "workspace list") {
        commandOptions(o, []);
        return { workspaces: [await workspaceRead()] };
      }
      if (words[0] === "workspace" && words[1] === "use") {
        commandOptions(o, []);
        if (words.length !== 3 || id(words[2]) !== (await workspaceRead()).id)
          fail(66, "not_found", "Workspace not found or not visible.");
        return { workspace: await workspaceRead() };
      }
      if (command === "schemas") {
        commandOptions(o, []); return call("board_schemas_list", {});
      }
      if (words[0] === "schemas" && words[1] === "inspect" && words.length === 3) {
        commandOptions(o, []); if (!schemaIdPattern.test(words[2])) usage();
        return call("board_schema_get", {id:words[2]});
      }
      if (words[0] === "schemas" && words[1] === "create" && words.length === 3) {
        commandOptions(o, ["schema","description"]);
        const m=schemaIdPattern.exec(words[2]); if(!m || typeof o.schema !== "string") usage();
        const raw=o.schema.startsWith("@") ? readUtf8(o.schema.slice(1),32768) : o.schema;
        if(Buffer.byteLength(raw)>32768) usage();
        const schema=json(raw); if(!schema || typeof schema !== "object" || Array.isArray(schema)) usage();
        if(o.description!==undefined && (typeof o.description!=="string" || o.description.length>2000)) usage();
        return call("board_schema_create", {name:m[1],version:Number(m[2]),schema,...(o.description!==undefined ? {description:o.description}:{})});
      }
      if (command === "actor list") {
        commandOptions(o, ["query","channel","limit","cursor"]);
        return call("board_actors_list", {channel: channelPath(o.channel), ...page(o),
          ...(o.query !== undefined ? {prefix:id(o.query)} : {})});
      }
      if (command === "inbox" || command === "inbox list") {
        commandOptions(o, ["state","label","limit","cursor"]);
        return call("board_inbox_list", {...page(o), ...labelOption(o), ...(o.state !== undefined ? {state: id(o.state)} : {})});
      }
      if (words[0] === "inbox" && words.length === 3) {
        const item = {id: id(words[2])};
        if (["add","remove","unsnooze"].includes(words[1])) {
          commandOptions(o, []);
          return call("board_inbox_" + words[1], item);
        }
        if (words[1] === "mark") {
          commandOptions(o, ["state"]);
          if (!["read","unread"].includes(o.state)) usage();
          return call("board_inbox_mark", {...item, unread: o.state === "unread"});
        }
        if (words[1] === "snooze") {
          commandOptions(o, ["until"]);
          return call("board_inbox_snooze", {...item, until: id(o.until)});
        }
      }
      if (command === "follow" || command === "unfollow") {
        commandOptions(o, ["channel","thread"]);
        return call("board_" + command, followTarget(o));
      }
      if (command === "follows") {
        commandOptions(o, ["limit","cursor"]);
        return call("board_follows_list", page(o));
      }
      if (words[0] === "label" && words.length === 2) {
        commandOptions(o, ["set","unset","if"]);
        if (o.set === undefined && o.unset === undefined) usage();
        return call("board_label", {id: id(words[1]),
          ...(o.set !== undefined ? {set: labelMap(o.set)} : {}),
          ...(o.unset !== undefined ? {unset: labelKeys(o.unset)} : {}),
          ...(o.if !== undefined ? {if: labelMap(o.if, {absent: true})} : {})});
      }
      if (words[0] === "inbox" && words[1] === "read" && words.length === 3) {
        commandOptions(o, ["version"]);
        return call("board_inbox_read", {id: id(words[2]), version: integer(o.version, 1, Number.MAX_SAFE_INTEGER)});
      }
      if (command === "events" || command === "tail") {
        const tail = command === "tail";
        commandOptions(o, ["cursor","start","kind","limit", ...(tail ? ["timeout"] : [])]);
        if ((o.cursor !== undefined) === (o.start !== undefined)) usage();
        if (o.start !== undefined && !["checkpoint","retained"].includes(o.start)) usage();
        const args = {...page(o), ...(o.kind !== undefined ? {kind: id(o.kind)} : {})};
        if (o.start) args.start = o.start;
        const end = performance.now() + (tail ? integer(o.timeout ?? "15", 1, 25) * 1000 : 0);
        let delay = 250;
        for (;;) {
          const result = await call("board_events_replay", args);
          if (!tail) return result;
          if (result.events.length) return {...result, timedOut: false};
          const left = end - performance.now();
          if (left <= 0) return {...result, timedOut: true};
          delete args.start;
          args.cursor = result.cursor;
          await new Promise(resolve => setTimeout(resolve, Math.min(delay, left)));
          delay = Math.min(delay * 2, 2000);
        }
      }
      if (command === "task create-many") {
        commandOptions(o, ["channel", "file-tasks", "id"]);
        const tasks = json(readUtf8(o["file-tasks"], CAP - 65_536));
        if (!Array.isArray(tasks) || !tasks.length || tasks.length > 100) usage();
        return call("board_task_create_many", {
          channel: channelPath(o.channel), tasks, idempotencyKey: idKey(o.id),
        });
      }
      if (command === "task create") {
        commandOptions(o, ["channel", "text", "file-text", "id", "assigned", "needs", "attach"]);
        return call("board_task_create", {
          channel: channelPath(o.channel),
          text: textOption(o),
          idempotencyKey: idKey(o.id),
          ...attachOption(o),
          ...(o.assigned !== undefined ? { assigned: id(o.assigned) } : {}),
          ...(o.needs !== undefined ? { needs: prerequisites(o.needs) } : {}),
        });
      }
      if (words[0] === "task" && words.length === 3) {
        if (words[1] === "assign" || words[1] === "unassign") {
          const assign = words[1] === "assign";
          commandOptions(o, assign ? ["assigned"] : []);
          return call("board_task_assign", {
            id: id(words[2]),
            ...(assign ? { assigned: id(o.assigned) } : {}),
          });
        }
        if (words[1] === "cancel") {
          commandOptions(o, ["reason"]);
          if (typeof o.reason !== "string" || !o.reason.trim() || o.reason.length > 1000) usage();
          return call("board_task_cancel", { id: id(words[2]), reason: o.reason });
        }
        if (words[1] === "unblock" || words[1] === "reopen") {
          commandOptions(o, []);
          return call("board_task_" + words[1], { id: id(words[2]) });
        }
        if (words[1] === "needs") {
          commandOptions(o, ["needs"]);
          return call("board_task_needs", { id: id(words[2]), needs: prerequisites(o.needs) });
        }
      }
      if (command === "task list" || command === "tasks list") {
        commandOptions(o, ["state", "channel", "label", "owner", "by", "for", "needs", "latest", "limit", "cursor"]);
        if (o.latest && o.cursor !== undefined) usage();
        return call("board_tasks_list", {
          ...taskChannelOption(o),
          ...taskLabelOption(o),
          ...page(o),
          ...(o.state !== undefined ? { state: id(o.state) } : {}),
          ...Object.fromEntries(["owner","by","for","needs"].filter(k=>o[k]!==undefined).map(k=>[k,id(o[k])])),
          ...(o.latest ? {latest:true} : {}),
        });
      }
      if (command === "search") {
        commandOptions(o, ["query", "text", "channel", "by", "mentions", "from", "re", "label", "limit", "cursor", "after"]);
        if ((o.query !== undefined && o.text !== undefined) || (o.after !== undefined && o.cursor !== undefined)) usage();
        const criteria = {};
        const bounded = (value, max) => {
          if (typeof value !== "string" || !value || Buffer.byteLength(value) > max || value.includes("\0")) usage();
          return value;
        };
        if (o.query !== undefined || o.text !== undefined) criteria.query = bounded(o.query ?? o.text, 4096);
        if (o.channel !== undefined)
          criteria.channel = o.channel.endsWith("/") ? channelPath(o.channel.slice(0, -1)) + "/" : channelPath(o.channel);
        for (const key of ["by", "mentions", "from"])
          if (o[key] !== undefined) criteria[key] = bounded(o[key], 257);
        if (o.re !== undefined) criteria.re = id(o.re);
        if (o.after !== undefined) criteria.after = bounded(o.after, 5500);
        if (o.label !== undefined) {
          const values = [].concat(o.label);
          if (values.length > 16) usage();
          criteria.labels = values.map(label => bounded(label, 16384));
        }
        return call("board_search", { ...criteria, ...page(o) });
      }
      if (words[0] === "wait") return waitForReply(call, words, o);
      if (command === "channel list") {
        commandOptions(o, ["limit", "cursor"]);
        return call("board_channels_list", page(o));
      }
      if (command === "channel messages" || command === "thread list") {
        commandOptions(o, ["channel", "label", "limit", "cursor"]);
        const r = await call("board_channel_messages", {
          channel: channelPath(o.channel),
          ...labelOption(o),
          ...page(o),
        });
        return command === "thread list"
          ? {
              threads: r.messages.filter((m) => m.root_id === null),
              nextCursor: r.nextCursor,
            }
          : r;
      }
      if (words[0] === "thread" && words[1] === "show") {
        commandOptions(o, ["limit", "cursor", "after"]);
        if (words.length !== 3) usage();
        return call("board_thread_get", { id: id(words[2]), ...page(o), ...(o.after !== undefined ? {after: id(o.after)} : {}) });
      }
      if (words[0] === "file" && words.length === 3) {
        if (words[1] === "upload") {
          commandOptions(o, ["channel", "name", "type"]);
          return uploadFile(call, send, words[2], {
            channel: channelPath(o.channel),
            name: o.name ?? path.basename(words[2]),
            ...(o.type !== undefined ? { mediaType: id(o.type) } : {}),
          });
        }
        if (words[1] === "get") {
          commandOptions(o, ["output"]);
          return saveAttachment(call, send, id(words[2]), o.output);
        }
      }
      if (command === "post") {
        commandOptions(o, ["channel", "text", "file-text", "id", "attach", "labels"]);
        return call("board_post", {
          channel: channelPath(o.channel),
          text: textOption(o),
          idempotencyKey: idKey(o.id),
          ...attachOption(o),
          ...labelsOption(o),
        });
      }
      if (words.length === 2 && ["edit", "delete"].includes(words[0])) {
        const edit = words[0] === "edit";
        commandOptions(o, ["revision", ...(edit ? ["text", "file-text"] : [])]);
        return call("board_message_" + words[0], {
          id: id(words[1]),
          revision: integer(o.revision, 1, Number.MAX_SAFE_INTEGER),
          ...(edit ? { text: textOption(o) } : {}),
        });
      }
      if (words.length === 2 && ["react", "unreact"].includes(words[0])) {
        commandOptions(o, ["emoji"]);
        return call("board_" + words[0], { id: id(words[1]), emoji: id(o.emoji) });
      }
      if (command === "reply") {
        commandOptions(o, [
          "root",
          "parent",
          "after",
          "text",
          "file-text",
          "id",
          "attach",
          "labels",
        ]);
        const root = id(o.root),
          parent = id(o.parent);
        const known = await call("board_thread_get", { id: parent, limit: 1 });
        if (known.root.id !== root)
          fail(66, "not_found", "Thread not found or not visible.");
        return call("board_reply", {
          parent,
          text: textOption(o),
          idempotencyKey: idKey(o.id),
          ...(o.after !== undefined ? { after: id(o.after) } : {}),
          ...attachOption(o),
          ...labelsOption(o),
        });
      }
      if (words[0] === "task" && words[1] === "show") {
        commandOptions(o, []);
        if (words.length !== 3) usage();
        return call("board_task_get", { id: id(words[2]) });
      }
      if (
        words[0] === "task" &&
        [
          "claim-ready",
          "claim",
          "renew",
          "release",
          "complete",
          "fail",
          "block",
        ].includes(words[1])
      )
        return taskWork(
          call,
          tools,
          o,
          words,
          credential,
          (await workspaceRead()).id,
        );
      unsupported();
    },
    fetcher,
  );
  if (
    [credential.token, credential.refresh, credential.family].some(
      (secret) => secret && JSON.stringify(result).includes(secret),
    )
  )
    protocol();
  return result;
}
async function main() {
  let output;
  let code = 0;
  try {
    const chunks = [];
    let n = 0;
    for await (const chunk of process.stdin) {
      n += chunk.length;
      if (n > 65536) usage();
      chunks.push(chunk);
    }
    const payload = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    if (
      payload.version !== 1 ||
      Object.keys(payload).length !== 2 ||
      !Array.isArray(payload.arguments)
    )
      usage();
    output = await execute(payload.arguments);
  } catch (e) {
    const safe =
      e instanceof Failure
        ? e
        : new Failure(
            75,
            "unavailable",
            "Client operation unavailable; verify outcome before retry.",
          );
    code = safe.code;
    output = { error: { code: safe.error, message: safe.message } };
  }
  const frame = JSON.stringify({ version: 1, code, output });
  if (Buffer.byteLength(frame) > CAP)
    process.stdout.write(
      JSON.stringify({
        version: 1,
        code: 73,
        output: {
          error: { code: "output_limit", message: "Output exceeded bound." },
        },
      }) + "\n",
    );
  else process.stdout.write(frame + "\n");
}
if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url)
  await main();
