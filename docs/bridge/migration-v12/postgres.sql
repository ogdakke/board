-- Proposed migration 12 (PostgreSQL 18.7). Design package only, not wired into src/db/migrate.
-- Additive-only: every statement creates a new sync_* table, index, or partial index.
-- It names no object introduced by Relay migration 11 (messages.blind).

CREATE TABLE sync_sources(
  workspace_id TEXT COLLATE "C" NOT NULL REFERENCES workspaces(workspace_id),
  source_id TEXT COLLATE "C" NOT NULL CHECK(length(source_id) BETWEEN 1 AND 64),
  provider TEXT COLLATE "C" NOT NULL CHECK(provider IN ('slack','github','linear')),
  config_json TEXT COLLATE "C" NOT NULL,
  secret_ref TEXT COLLATE "C",
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=created_ms),
  PRIMARY KEY(workspace_id,source_id)
);

CREATE TABLE sync_channels(
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  external_channel TEXT COLLATE "C" NOT NULL CHECK(length(external_channel) BETWEEN 1 AND 300),
  board_channel_id TEXT COLLATE "C" NOT NULL,
  inbound BOOLEAN NOT NULL DEFAULT TRUE,
  outbound BOOLEAN NOT NULL DEFAULT TRUE,
  state TEXT COLLATE "C" NOT NULL DEFAULT 'active' CHECK(state IN ('pending','active','paused')),
  state_reason TEXT COLLATE "C",
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  PRIMARY KEY(workspace_id,source_id,external_channel),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,board_channel_id) REFERENCES channels(workspace_id,channel_id)
);

CREATE INDEX sync_channels_board ON sync_channels(workspace_id,board_channel_id);

CREATE TABLE sync_threads(
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  external_thread TEXT COLLATE "C" NOT NULL CHECK(length(external_thread) BETWEEN 3 AND 300),
  board_thread_id TEXT COLLATE "C" NOT NULL,
  owner_actor_id TEXT COLLATE "C",
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  PRIMARY KEY(workspace_id,source_id,external_thread),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,board_thread_id) REFERENCES messages(workspace_id,message_id)
);

CREATE INDEX sync_threads_board ON sync_threads(workspace_id,board_thread_id);

CREATE TABLE sync_targets(
  workspace_id TEXT COLLATE "C" NOT NULL,
  board_thread_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  target TEXT COLLATE "C" NOT NULL CHECK(length(target) BETWEEN 3 AND 300),
  target_kind TEXT COLLATE "C" NOT NULL CHECK(target_kind IN ('channel','thread')),
  external_thread TEXT COLLATE "C",
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  PRIMARY KEY(workspace_id,board_thread_id,target),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,board_thread_id) REFERENCES messages(workspace_id,message_id)
);

CREATE INDEX sync_targets_target ON sync_targets(workspace_id,target);

CREATE TABLE sync_message_meta(
  workspace_id TEXT COLLATE "C" NOT NULL,
  message_id TEXT COLLATE "C" NOT NULL,
  no_sync BOOLEAN NOT NULL DEFAULT FALSE,
  origin_json TEXT COLLATE "C",
  from_source TEXT COLLATE "C",
  imported_by TEXT COLLATE "C",
  links_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
  PRIMARY KEY(workspace_id,message_id),
  FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id)
);

CREATE TABLE sync_links(
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  external_thread TEXT COLLATE "C" NOT NULL CHECK(length(external_thread) BETWEEN 3 AND 300),
  external_message TEXT COLLATE "C" NOT NULL CHECK(length(external_message) BETWEEN 1 AND 300),
  board_message_id TEXT COLLATE "C" NOT NULL,
  role TEXT COLLATE "C" NOT NULL CHECK(role IN ('origin','copy')),
  target TEXT COLLATE "C",
  files_state TEXT COLLATE "C" NOT NULL DEFAULT 'unknown' CHECK(files_state IN ('unknown','refused','stored')),
  files_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  PRIMARY KEY(workspace_id,source_id,external_thread,external_message),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,board_message_id) REFERENCES messages(workspace_id,message_id),
  CHECK((role='origin' AND target IS NULL) OR (role='copy' AND target IS NOT NULL))
);

CREATE INDEX sync_links_message ON sync_links(workspace_id,board_message_id);
CREATE UNIQUE INDEX sync_links_origin ON sync_links(workspace_id,board_message_id) WHERE role='origin';
CREATE UNIQUE INDEX sync_links_copy ON sync_links(workspace_id,board_message_id,target) WHERE role='copy';

CREATE TABLE sync_actors(
  workspace_id TEXT COLLATE "C" NOT NULL,
  actor_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  external_id TEXT COLLATE "C" NOT NULL CHECK(length(external_id) BETWEEN 1 AND 300),
  platform TEXT COLLATE "C" NOT NULL CHECK(length(platform) BETWEEN 1 AND 64),
  person TEXT COLLATE "C",
  handle TEXT COLLATE "C" NOT NULL,
  name TEXT COLLATE "C" NOT NULL,
  avatar TEXT COLLATE "C",
  via_name TEXT COLLATE "C" NOT NULL DEFAULT '',
  is_bot BOOLEAN NOT NULL DEFAULT FALSE,
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  PRIMARY KEY(workspace_id,actor_id),
  UNIQUE(workspace_id,source_id,external_id),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(actor_id) REFERENCES actors(actor_id)
);

CREATE TABLE sync_imports(
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  import_id TEXT COLLATE "C" NOT NULL CHECK(length(import_id) BETWEEN 1 AND 300),
  message_id TEXT COLLATE "C" NOT NULL,
  author_actor_id TEXT COLLATE "C" NOT NULL,
  channel_id TEXT COLLATE "C" NOT NULL,
  root_id TEXT COLLATE "C",
  reply_to_id TEXT COLLATE "C",
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  PRIMARY KEY(workspace_id,source_id,import_id),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id),
  FOREIGN KEY(workspace_id,channel_id) REFERENCES channels(workspace_id,channel_id),
  FOREIGN KEY(author_actor_id) REFERENCES actors(actor_id)
);

CREATE TABLE sync_inbound(
  inbound_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  delivery_id TEXT COLLATE "C" NOT NULL CHECK(length(delivery_id) BETWEEN 1 AND 300),
  thread TEXT COLLATE "C" NOT NULL CHECK(length(thread) BETWEEN 3 AND 300),
  event_json TEXT COLLATE "C" NOT NULL,
  raw_json TEXT COLLATE "C",
  received_ms BIGINT NOT NULL CHECK(received_ms>=0),
  available_ms BIGINT NOT NULL CHECK(available_ms>=0),
  attempts BIGINT NOT NULL DEFAULT 0 CHECK(attempts>=0),
  lease_token TEXT COLLATE "C",
  lease_until_ms BIGINT,
  acked_ms BIGINT,
  result_json TEXT COLLATE "C",
  failed_ms BIGINT,
  error TEXT COLLATE "C",
  UNIQUE(workspace_id,source_id,delivery_id),
  CHECK((lease_token IS NULL AND lease_until_ms IS NULL) OR (lease_token IS NOT NULL AND lease_until_ms IS NOT NULL)),
  CHECK(acked_ms IS NULL OR failed_ms IS NULL),
  CHECK(failed_ms IS NULL OR error IS NOT NULL),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id)
);

CREATE INDEX sync_inbound_lane ON sync_inbound(workspace_id,source_id,thread,acked_ms,failed_ms,available_ms,received_ms,inbound_id);

CREATE TABLE sync_outbound(
  outbound_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  target TEXT COLLATE "C" NOT NULL CHECK(length(target) BETWEEN 3 AND 300),
  board_message_id TEXT COLLATE "C",
  board_thread_id TEXT COLLATE "C",
  action TEXT COLLATE "C" NOT NULL CHECK(action IN ('post','edit','delete','react','files','typing')),
  dedupe_key TEXT COLLATE "C" NOT NULL CHECK(length(dedupe_key) BETWEEN 1 AND 300),
  lane_key TEXT COLLATE "C" NOT NULL CHECK(length(lane_key) BETWEEN 1 AND 300),
  payload_json TEXT COLLATE "C" NOT NULL,
  attempts BIGINT NOT NULL DEFAULT 0 CHECK(attempts>=0),
  available_ms BIGINT NOT NULL CHECK(available_ms>=0),
  lease_token TEXT COLLATE "C",
  lease_until_ms BIGINT,
  completed_ms BIGINT,
  failed_ms BIGINT,
  error TEXT COLLATE "C",
  error_class TEXT COLLATE "C" CHECK(error_class IS NULL OR error_class IN ('temporary','rate_limit','permanent','ambiguous')),
  created_ms BIGINT NOT NULL CHECK(created_ms>=0),
  UNIQUE(workspace_id,source_id,dedupe_key),
  CHECK((lease_token IS NULL AND lease_until_ms IS NULL) OR (lease_token IS NOT NULL AND lease_until_ms IS NOT NULL)),
  CHECK(completed_ms IS NULL OR failed_ms IS NULL),
  CHECK(failed_ms IS NULL OR error IS NOT NULL),
  CHECK(error_class IS NULL OR error_class <> 'permanent' OR failed_ms IS NOT NULL),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id),
  FOREIGN KEY(workspace_id,board_message_id) REFERENCES messages(workspace_id,message_id),
  FOREIGN KEY(workspace_id,board_thread_id) REFERENCES messages(workspace_id,message_id)
);

CREATE INDEX sync_outbound_ready ON sync_outbound(workspace_id,source_id,target,lane_key,completed_ms,failed_ms,available_ms,outbound_id);

CREATE TABLE sync_cursors(
  workspace_id TEXT COLLATE "C" NOT NULL,
  source_id TEXT COLLATE "C" NOT NULL,
  cursor_key TEXT COLLATE "C" NOT NULL CHECK(length(cursor_key) BETWEEN 1 AND 300),
  position TEXT COLLATE "C" NOT NULL,
  updated_ms BIGINT NOT NULL CHECK(updated_ms>=0),
  PRIMARY KEY(workspace_id,source_id,cursor_key),
  FOREIGN KEY(workspace_id,source_id) REFERENCES sync_sources(workspace_id,source_id)
);
