import { useSyncExternalStore } from "react"
import { ApiError, explain, type BoardApi } from "./api"

/** A post on its way: shown at once, replaced by the board's message when it lands.
 * The id is both the pending key and the message creation key, so Retry sends the
 * exact same key and a response lost after commit cannot create a second post.
 * Ported from pinned Board inspector board.ts:725-795, store.ts:18-34, message.tsx:501-562. */
export type PendingPost = {
  id: string
  actorId: string
  actorName: string
  workspaceId: string
  channel: string
  /** Thread root for a reply; absent for a new thread. */
  root?: string
  /** Parent message for a nested reply; defaults to root. */
  parent?: string
  text: string
  noSync: boolean
  labels: Record<string, string>
  task?: { needs: string[] }
  files?: File[]
  attachments?: string[]
  createdAt: string
  sending: boolean
  error: string | null
  /** Server message id once the write succeeded, while the view refetches to swap the row. */
  landedId?: string
}

export type PendingInput = Omit<PendingPost, "createdAt" | "sending" | "error">
type Options = { api: BoardApi; onSent?: () => void | Promise<void>; onDone?: () => void; onSessionEnd?: () => void }
type Job = Options & { controller?: AbortController }

let posts: PendingPost[] = []
const jobs = new Map<string, Job>()
const listeners = new Set<() => void>()
const EMPTY: PendingPost[] = []

function emit() {
  for (const listener of [...listeners]) listener()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function usePendingPosts(actorId: string, workspaceId: string): PendingPost[] {
  const all = useSyncExternalStore(subscribe, () => posts, () => EMPTY)
  return all.filter((post) => post.actorId === actorId && post.workspaceId === workspaceId)
}

function update(id: string, patch: Partial<PendingPost>) {
  posts = posts.map((post) => (post.id === id ? { ...post, ...patch } : post))
  emit()
}

/** The error wording the composer already used; a failed post stays in the list
 * with Retry and Discard instead of silently losing what was typed. */
export function sendProblem(error: unknown, task: boolean): string {
  if (error instanceof ApiError && (error.kind === "unknownCommit" || error.kind === "unavailable"))
    return "Couldn’t reach Plasma. Your " + (task ? "task" : "message") + " is still here. Sending it again won’t post it twice."
  if (error instanceof ApiError && error.kind === "conflict")
    return "Plasma didn’t accept that. Your " + (task ? "task" : "message") + " is still here. Try sending it again."
  if (error instanceof ApiError && error.kind === "missing")
    return "This conversation is no longer available. Your " + (task ? "task" : "message") + " is still here."
  return explain(error)
}

function attempt(id: string) {
  const job = jobs.get(id)
  const post = posts.find((entry) => entry.id === id)
  if (!job || !post) return
  const controller = new AbortController()
  job.controller = controller
  update(id, { sending: true, error: null })
  void (async () => {
    try {
      let attachments = post.attachments
      if (post.files?.length && !attachments) {
        const ids: string[] = []
        for (const file of post.files) ids.push((await job.api.upload(controller.signal, post.channel, file)).id)
        if (controller.signal.aborted) return
        attachments = ids
        update(id, { attachments })
      }
      const content = {
        ...(attachments?.length ? { attachments } : {}),
        ...(Object.keys(post.labels).length ? { labels: post.labels } : {}),
        ...(post.noSync ? { noSync: true } : {}),
      }
      const sent = post.task
        ? await job.api.createTask(controller.signal, post.channel, post.text, post.id, post.task.needs, content)
        : await job.api.post(controller.signal, post.root
          ? { id: post.id, text: post.text, re: post.parent ?? post.root, ...content }
          : { id: post.id, channel: post.channel, text: post.text, ...content })
      if (controller.signal.aborted) return
      const live = jobs.get(id)
      if (!live) return
      // The write landed. Keep the row until the view shows this message id or
      // its refetch has committed; the pending row is then replaced in one step,
      // never shown together with the real message.
      update(id, { sending: false, error: null, landedId: sent.id })
      if (jobs.get(id) !== live) return
      const done = live.onDone
      live.onDone = undefined
      done?.()
      let waiting: void | Promise<void> = undefined
      try { waiting = live.onSent?.() } catch {}
      const settle = () => {
        if (jobs.get(id) !== live) return
        jobs.delete(id)
        posts = posts.filter((entry) => entry.id !== id)
        emit()
      }
      if (waiting && typeof (waiting as Promise<void>).then === "function") Promise.resolve(waiting).then(settle, settle)
      else window.setTimeout(settle, 0)
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof ApiError && error.kind === "signedOut") { job.onSessionEnd?.(); return }
      const failure = sendProblem(error, Boolean(post.task))
      if (error instanceof ApiError && error.code === "attachment_not_found") {
        // Expired uploaded ids cannot be reused. Keep the File objects so Retry
        // uploads them again under the same message creation key.
        update(id, { sending: false, error: failure, attachments: undefined })
      } else {
        // An uncertain commit may already hold these ids: keep them for Retry.
        update(id, { sending: false, error: failure })
      }
    } finally {
      if (job.controller === controller) job.controller = undefined
    }
  })()
}

/** Show a post immediately and send it in the background. */
export function sendPending(input: PendingInput, options: Options) {
  const post: PendingPost = { ...input, createdAt: new Date().toISOString(), sending: true, error: null }
  posts = [...posts, post]
  jobs.set(input.id, { ...options })
  emit()
  attempt(input.id)
}

/** Retry reuses the pending entry's id/key and any already uploaded attachments. */
export function retryPending(id: string, options: Options) {
  const post = posts.find((entry) => entry.id === id)
  if (!post || post.sending) return
  const previous = jobs.get(id)
  previous?.controller?.abort()
  jobs.set(id, { ...options, onDone: options.onDone ?? previous?.onDone })
  update(id, { error: null, sending: true, landedId: undefined })
  attempt(id)
}

/** A view that now shows this landed message removes the pending row at once. */
export function confirmPending(id: string) {
  if (!jobs.has(id)) return
  jobs.delete(id)
  posts = posts.filter((entry) => entry.id !== id)
  emit()
}

/** Discard removes the pending row and stops any request still in flight. */
export function discardPending(id: string) {
  jobs.get(id)?.controller?.abort()
  jobs.delete(id)
  posts = posts.filter((entry) => entry.id !== id)
  emit()
}

/** Sign-out / session reset clears pending rows for the old identity. */
export function clearPending() {
  for (const job of jobs.values()) job.controller?.abort()
  jobs.clear()
  posts = []
  emit()
}
