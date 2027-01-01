# Relay channel-create parity notes

## Channel create and first post

- `POST /channels` follows Board `writes.ts:894-917`: stored authority
  (role, board grants and delegated grant) and the caller's `x-board-can`
  both need `read` and `post` at the destination path; an existing visible
  channel returns `created: false`; refusal is identical for existing,
  hidden and missing paths and writes no row.
- A first post that creates a channel (`open_channel`) follows Board
  `writes.ts:186`: stored authority still needs `read` and `post` at the
  destination path, while the caller's own `x-board-can` narrowing only
  needs `post` for the post operation. Thus `x-board-can: *=post` can start
  a channel; read-only, other-path and empty narrowing cannot.
- Known deliberate difference: a caller whose stored grant gives only
  `post` at the destination path still cannot start a missing channel in
  Plasma because stored `read+post` is required, while Board `writePost`
  asks only `post`. Do not widen Plasma to stored post-only creation
  without separate approval.
