# C5/C7 attachment size and behavior supplement

Upstream Board revision `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`
defines `DIRECT_UPLOAD_BYTES_MAX = 100 * 1024 * 1024` (104857600 bytes;
100 MiB). Its Vercel adapter uses signed direct object-store uploads over
4 MiB. Plasma's existing native transfer endpoint works with both supported
storage drivers and keeps its authenticated transfer ticket and immutable
storage semantics. It supports the same per-file cap, without adding a
cloud-specific transfer provider.

| Setting | Default | Range |
| --- | ---: | --- |
| `server.max_request_bytes` | 104857600 | 1024–104857600 |
| `upload.max_bytes` | lower of request cap and staging quota | 1–104857600, not above either bound |
| `upload.staging_quota_bytes` | 268435456 | 1–1099511627776 |

Explicit lower operator limits still apply. Explicit contradictory values
remain invalid. Native storage uses bounded chunks; the HTTP worker
buffers one decoded request body. The 512 MiB aggregate decoded request-body
budget is reserved per active request before its body is read as the smaller
of its declared Content-Length and the route limit (the route limit for
chunked or unknown length), released on close, and expires at the request
deadline if a peer disconnects mid-body. The connection pool keeps 16
browser-usable request connections (40 native slots total with the SSE
branch's 16 stream connections and 8 headroom slots), a maximum of 8
concurrent worker operations, and overloaded body reservations receive 503
with `Retry-After: 1`; over stream caps get 429 with `Retry-After: 1`. This is
a decoded body reservation bound, not a whole-process RSS claim. Staged data
remains bounded by the configured quota.

New uploads refuse leading-dot filenames. Unsatisfiable ranges return 416
with `range_not_satisfiable`, the total size, and no bytes. A new task may
link up to ten already uploaded files in the same workspace/channel,
atomically with its root post; the same owner, size, expiry, authorization
and one-time link checks as ordinary posts apply. A different attachment
list under the same idempotency key is a conflict. Previously stored
metadata and historical empty-file-list retry digests remain valid.

The original C5/C7 v1 documents and archived proof fixtures describe
their original limits and are intentionally unmodified. Current limits
and integration are tested by current config, storage and attachment
fixtures; old evidence alone is not proof of the larger limit.
