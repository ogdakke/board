import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react"
import { Dialog } from "@base-ui/react/dialog"
import { IconHash } from "@pierre/icons/beta"
import { find, places, type Place } from "../lib/places"
import { href, navigate } from "../lib/routes"

// Going somewhere by its name. Cmd+K or Cmd+P, Ctrl off a Mac, puts a field
// over the page: what's typed finds a workspace view or channel, the arrows
// pick one, and Enter goes there. Mirrors the pinned Board inspector's jump.tsx.

/** Whether a key press is with the platform's own modifier: Cmd on a Mac, Ctrl anywhere else. */
const mod = (event: KeyboardEvent) => (/Mac|iPhone|iPad/.test(navigator.platform) ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey)

/** The keys that open it, as this platform writes them: for a button that opens it too. */
export const JUMP_KEYS = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl+K"

/** Whether the field is over the page, and the way to put it there: its keys work from wherever the caret is. */
export function useJump() {
  const [open, setOpenState] = useState(false)
  const restoreFocus = useRef<HTMLElement | null>(null)
  const setOpen = useCallback((next: boolean, returnTo?: HTMLElement) => {
    setOpenState((now) => {
      if (next === now) return now
      if (next) {
        const active = returnTo ?? (typeof document !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null)
        restoreFocus.current = active
      }
      return next
    })
  }, [])
  useEffect(() => {
    const jump = (event: KeyboardEvent) => {
      // Do not steal keys from an active IME composition.
      if (event.isComposing || event.keyCode === 229) return
      if (!mod(event) || event.shiftKey || event.altKey || !["k", "p"].includes(event.key.toLowerCase())) return
      // The rich composer already keeps Mod+K for Insert link. Leave that
      // local shortcut alone; Ctrl/Cmd+P still opens jump from there.
      const target = event.target
      if (event.key.toLowerCase() === "k" && target instanceof Element && target.closest(".board-editor")) return
      // Board parity: Ctrl+P (Cmd+P on a Mac) normally opens Print; override
      // it only because Board maps both K and P to this go-to dialog.
      event.preventDefault()
      event.stopPropagation()
      setOpenState((now) => {
        if (!now) {
          restoreFocus.current = typeof document !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null
        }
        return !now
      })
    }
    addEventListener("keydown", jump, true)
    return () => removeEventListener("keydown", jump, true)
  }, [])
  useEffect(() => {
    if (open) return
    const target = restoreFocus.current
    if (!target) return
    restoreFocus.current = null
    if (target.isConnected) target.focus({ preventScroll: true })
  }, [open])
  return { open, setOpen, restoreFocus }
}

/** The field over the page, while it's open: made anew each time, so it opens with nothing typed. */
export function Jump(props: {
  channels: readonly string[]
  workspace: string
  operations: readonly string[]
  loading: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  restoreFocus: { current: HTMLElement | null }
}) {
  return props.open ? <Field {...props} /> : null
}

/** The field, and under it the places that answer what's typed. */
function Field({ channels, workspace, operations, loading, onOpenChange, restoreFocus }: {
  channels: readonly string[]
  workspace: string
  operations: readonly string[]
  loading: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  restoreFocus: { current: HTMLElement | null }
}) {
  const [typed, setTyped] = useState("")
  const [active, setActive] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const listId = "jump-list"
  const all = places(channels, workspace, operations)
  const found = find(all, typed)
  const current = found.length ? Math.min(active, found.length - 1) : 0
  const optionId = (index: number) => `jump-option-${index}`

  useEffect(() => {
    if (!found.length) return
    list.current?.querySelector<HTMLElement>(`[data-jump-index="${current}"]`)?.scrollIntoView({ block: "nearest" })
  }, [current, typed, found.length])

  const choose = (place: Place | undefined) => {
    if (!place) return
    const to = { ...place.to, workspace }
    // A move to another view lets the route focus the new page; a same-page
    // selection returns focus to where the reader was.
    if (href(to) !== location.pathname + location.search) restoreFocus.current = null
    onOpenChange(false)
    navigate(to)
  }

  const key = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
    if (event.key === "ArrowDown") {
      event.preventDefault()
      if (found.length) setActive((current + 1) % found.length)
    } else if (event.key === "ArrowUp") {
      event.preventDefault()
      if (found.length) setActive((current - 1 + found.length) % found.length)
    } else if (event.key === "Enter") {
      event.preventDefault()
      choose(found[current])
    } else if (event.key === "Escape") {
      event.preventDefault()
      event.stopPropagation()
      onOpenChange(false)
    }
  }

  return (
    <Dialog.Root open onOpenChange={(next) => { if (!next) onOpenChange(false) }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="jump-backdrop" />
        <Dialog.Popup
          className="jump-dialog"
          aria-label="Go to"
          initialFocus={input}
          finalFocus={() => false}
          onKeyDownCapture={(event) => {
            // Escape shuts it at once, whatever is typed, unless an IME is
            // composing: then Escape belongs to the composition.
            if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) {
              if (event.key === "Escape") event.stopPropagation()
              return
            }
            if (event.key !== "Escape") return
            event.stopPropagation()
            event.preventDefault()
            onOpenChange(false)
          }}
        >
          <Dialog.Title className="sr-only">Go to a channel</Dialog.Title>
          <input
            ref={input}
            className="jump-field"
            type="text"
            role="combobox"
            aria-label="Go to a channel"
            aria-expanded="true"
            aria-autocomplete="list"
            aria-controls={listId}
            aria-activedescendant={found.length ? optionId(current) : undefined}
            placeholder="Go to a channel…"
            spellCheck={false}
            autoComplete="off"
            value={typed}
            onChange={(event) => { setTyped(event.target.value); setActive(0) }}
            onKeyDown={key}
          />
          <div className="jump-list" role="listbox" id={listId} aria-label="Places" ref={list}>
            {found.map((place, index) => (
              <div
                key={place.key}
                id={optionId(index)}
                data-jump-index={index}
                className="jump-item"
                role="option"
                aria-selected={index === current}
                onMouseDown={(event) => event.preventDefault()}
                onPointerMove={() => setActive(index)}
                onClick={() => choose(place)}
              >
                {place.kind === "channel" ? <IconHash size={12} aria-hidden="true" /> : <span className="jump-view" aria-hidden="true" />}
                <span className="name">{place.name}</span>
              </div>
            ))}
          </div>
          {loading ? (
            <div className="jump-loading" role="status">Loading channels…</div>
          ) : found.length === 0 ? (
            <div className="empty-item" role="status">Nothing by that name</div>
          ) : null}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
