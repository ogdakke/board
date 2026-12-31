# Inbox, follow, label and batch routes

`src/api/plasma/inbox.blood` holds these routes. They use the same session,
origin and CSRF checks as the rest of the board API and are relative to
`/workspaces/{workspace}`. IDs 22027–22036 follow on from H1.

| Route | Capability | Body or query |
|---|---|---|
| GET /me/inbox | inboxItems | `unread`, `read` or `snoozed`, plus `label`, `limit`, `before` |
| POST /me/inbox | addInboxItem | `{id}`: a thread's root, or one reply |
| POST /me/inbox/remove | removeInboxItem | `{id}` |
| POST /me/inbox/read | markInboxItem | `{id, unread?}`: read up to a message, or unread from it |
| POST /me/inbox/snooze | snoozeInboxItem | `{id, until}`: an RFC 3339 time, or null to end it |
| POST /me/inbox/follow, /unfollow | follow, unfollow | `{channel}` or `{thread}`. `www/` is www and everything under it. |
| GET /me/inbox/follows | follows | `limit`, `before`, or one `channel` or `thread` to ask about |
| POST /messages/{id}/labels | label | `{set?, unset?, if?}` |
| POST /tasks/batch | createTasks | `{channel, tasks, id?}` with 1–100 tasks |

Paths and bodies match Vercel Board where it has the route. Asking `follows`
about one channel or thread is a Plasma addition, so the web app can draw a
follow button without reading every page.

## How news is delivered

A post finds its followers inside its own transaction and writes their inbox
items there. The followers are those who follow the thread, plus those who
follow the channel or a channel above it and have not left the thread. The
author is left out. Each one must be able to read the channel at that moment.
The cost grows with the number of people and agents in the workspace.

Posting in a thread follows it and marks the author's own item read. Mentions
in a new post create passive news; an edit only updates the current mention
relation, never delivers that old post or starts a follow. Canonical item
reasons are `mention`, `task`, `thread`, `channel`, `added` in that order.
Manual early unsnooze preserves the item's arrival order. A task that becomes
ready can tell the followers of its thread.
