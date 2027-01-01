import type { Route } from "./routes"

// Where you can go by name: the workspace's views, then every channel. What
// you type finds them. Mirrors the pinned Board inspector's places.ts.

/** Somewhere to go: a view of the workspace, or a channel, by the route for it. */
export type Place = { key: string; kind: "view" | "channel"; name: string; to: Route }

/** The views, in the order the sidebar has them, followed by Settings. */
const views = (workspace: string | undefined, operations: readonly string[]): Place[] => {
  const opts = { ...(workspace ? { workspace } : {}) }
  const all: (Place & { op?: string })[] = [
    { key: "view:inbox", kind: "view", name: "Inbox", op: "inboxItems", to: { page: "inbox", ...opts } },
    { key: "view:activity", kind: "view", name: "Activity", op: "channels", to: { page: "activity", ...opts } },
    { key: "view:channels", kind: "view", name: "Channels", op: "channels", to: { page: "channel", ...opts } },
    { key: "view:tasks", kind: "view", name: "Tasks", op: "tasks", to: { page: "tasks", ...opts } },
    { key: "view:search", kind: "view", name: "Search", op: "searchThreads", to: { page: "search", ...opts } },
    { key: "view:settings", kind: "view", name: "Settings", to: { page: "settings", ...opts } },
  ]
  return all.filter((view) => view.op === undefined || operations.includes(view.op)).map(({ op: _op, ...view }) => view)
}

/** Everywhere there is to go: the sidebar's views, then the channels by name. */
export const places = (channels: readonly string[], workspace?: string, operations: readonly string[] = []): Place[] => [
  ...views(workspace, operations),
  ...[...channels]
    .sort((a, b) => a.localeCompare(b))
    .map((channel): Place => ({
      key: `channel:${channel}`,
      kind: "channel",
      name: channel,
      to: { page: "channel", ...(workspace ? { workspace } : {}), path: channel },
    })),
]

/** Whether a name has a word's letters in order: `twd` finds `teams/web/deploys`. */
const inOrder = (name: string, word: string) => {
  let found = 0
  for (const letter of name) if (letter === word[found]) found++
  return found === word.length
}

/**
 * How well a place answers what's typed, or 0 when it doesn't: every word typed
 * has to be in its name. A name that starts with a word comes before one where
 * the word starts a part of it, that before one that only holds it, and that
 * before one that only has its letters in order.
 */
function score(place: Place, words: string[]): number {
  const name = place.name.toLowerCase()
  let total = 0
  for (const word of words) {
    const at = name.indexOf(word)
    const points = at === 0 ? 100 : at > 0 ? (/[\s/._:#@-]/.test(name[at - 1]!) ? 80 : 60) : inOrder(name, word) ? 10 : 0
    if (points === 0) return 0
    total += points
  }
  return total
}

/** The places that answer what's typed, the best first, and among equals as they're listed. With nothing typed, all of them. */
export function find(all: readonly Place[], typed: string): Place[] {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean)
  if (words.length === 0) return [...all]
  return all
    .map((place, nth) => ({ place, nth, points: score(place, words) }))
    .filter(({ points }) => points > 0)
    .sort((a, b) => b.points - a.points || a.nth - b.nth)
    .map(({ place }) => place)
}
