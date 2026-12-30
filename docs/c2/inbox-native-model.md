# Native pure inbox and following model

Reference commit `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`, verified
`packages/board/src/server/inbox.ts` SHA-256
`a2b1b9c3b503756de3fa59526248e199c3294ca33bf353be1687c0aa990b1461`.
The current native model is **not wired to a database or runtime**. It is a
small deterministic transition kernel and differential test prerequisite for
the later inbox storage revision after the V10 catalog is settled.

## Ledger invariants

`board.inbox.ReaderLedger` binds a reader session to one exact opaque actor
identity. It accepts checked committed reader-session events in increasing
index order. Message and task-news positions represent the board log index,
not a wall time or opaque message ID; an eventual repository must map its
IDs to durable authoritative positions independently of feed retention.
The model does not authorize requests or enumerate actors. The pure item
transition retains exact arrived unread positions, newest 1000 only, and
separately tracks task news at its own position. A passive arrival can never
re-add an already-read position; an explicit mark-unread replaces unread
positions intentionally. Two histories with identical aggregate unread count
and first message can still have different later edges: the fixture proves
those edges remain distinct after a partial read. All reason choices are
canonical, and adding an existing item preserves arrival order/unread state.

Snooze stores its deadline. Manual unsnooze changes version/status rather
than arrival ordering or passive marker. `due_wakes` selects only the exact
recipient's currently due stored deadline; it doesn't sleep, schedule or
mutate anything. A committed wake compares the expected deadline, clears
that snooze once, and advances arrival order and passive marker. An older
wake cannot end a replacement snooze or one already ended by new news.
The future transactional adapter must generate an idempotent wake identity,
revalidate the exact item/deadline and commit the event before applying it.

`coalesce` uses reader-session positions and bounded 200-position pages.
It selects each changed item once, including final removals, from the current
folded state. An arrival or actual wake within the page remains the reported
change even when the reader marked/snoozed that item afterwards; the item
view is current. The passive event position determines the output order;
manual changes don't hide what arrived. Hidden items **and** removals are
filtered by a supplied current exact-readable-path set. The caller must
establish that set with the real policy and exact reader in one consistent
scope; the model refuses foreign reader/history and never grants access
from this data. It does not implement realtime waits, cursors, server
cancellation, rendering, storage, actual event append or replay transport.

`FollowingLedger` keeps path-only channel/subtree keys, including future
paths, and exact thread-root keys. It stores `asked`, `mentioned` and `posted`
provenance and committed follow order separately from wall time. A thread
left tombstone suppresses channel coverage until an actual new post,
mention or explicit follow restores positive following. Path coverage is
slash-delimited, so `ci/` covers `ci` and `ci/build`, not `ci-other`.
Changing a channel's path moves existing item projection but does not
move its path follow. Candidate post/task-ready reasons always compare the
exact selected actor ID; ancestor/child/profile ownership is not inbox
identity. These are candidate reasons only, not a permission grant. Actual
producer authorization, no self-news and ordered/idempotent delivery are
separate adapter responsibilities; no worker is active here.

## Legacy unread transition stays fail-closed

Do not infer missing unread edges from arbitrary historical thread replies.
`proven_legacy_edges` accepts only an empty old aggregate or a count of one
with an independently verified exact message position. Any multi-message
aggregate or one whose source position is unavailable returns unresolved
(`None`), not fabricated positions. An eventual migration must preserve
such unresolved aggregate state without claiming it is exact; an exact
partial read cannot safely operate on it. Explicit reader read-all or
mark-unread can establish new canonical edges. Historical unread task-news
without an exact arrival position must likewise remain historical until the
reader explicitly resolves it. No destructive preview reset, schema change,
legacy expansion or inference from a quiet reply has taken place.

## Reproducible differential evidence

```sh
node tests/inbox/refresh-vectors.mjs /path/to/board /tmp/inbox-vectors.json
cmp /tmp/inbox-vectors.json tests/inbox/vectors.json
sh tests/inbox/run-model.sh
```

The Node 24 oracle checks both pinned revision and exact source hash, strips
only TypeScript annotations, and runs upstream's actual following/reader
reducers, `changes`, due-wake selection and candidate reason expressions in
a pure in-memory adapter. No Plasma implementation computes expectations.
The `once` adapter records expected wake events only; it doesn't perform
network or runtime event writes. Actual immutable expected fixtures
regenerate byte-for-byte, SHA-256
`5a75bf92c7ea252b417094853dd89a8926f0d8418255f7aeb49aa6b1674f9297`.
Existing pinned upstream semantic checks remain 17/17 passed.

Exact actual native tested revision
`b4ea90d2b6559f440b654a613cbe9da55aa23ad6` (tree
`301575215186cf4da6dd5d7261b1b0d670387ae4`), Blood 0.0.26, standalone
native typecheck/build/run green:

| Differential fixture | Count |
| --- | ---: |
| Reader histories | 48 |
| Committed reader events applied | 3,251 |
| Exact coalesced pages compared | 699 |
| Due wake candidate lists compared | 144 |
| Following histories | 38 |
| Committed follow events applied | 1,300 |
| Coverage/post/ready candidate decisions compared | 3,420 |
| Exact slash-path coverage checks | 70 |

Additional local safety controls (not upstream differential results) passed:
foreign/ancestor reader cannot mutate or replay the selected reader's state;
duplicate session index fails; malformed or wildcard paths cannot broaden
coverage; ambiguous legacy aggregate returns unresolved, and corrupt empty
aggregate with a known unread edge fails. No F0 native event/restart suite,
production writes, database migration, live worker or scheduler activation.
The pure model is not a claim that the next storage or runtime adapter has
passed native database concurrency, authorization or restart tests.
