import { useEffect, useState } from "react"
export type Page = "sign-in" | "workspaces" | "channel" | "thread" | "inbox" | "search" | "tasks" | "task" | "settings"
const pages = new Set<Page>(["sign-in","workspaces","channel","thread","inbox","search","tasks","task","settings"])
export type Route = { page: Page; workspace?: string; path?: string; root?: string; reply?: string; state?: string }
function opaque(s: string | null): string | undefined { return s && s.length <= 512 && !/[\x00-\x1f\x7f]/.test(s) ? s : undefined }
export function parseRoute(url = new URL(location.href)): Route {
  const page = url.pathname.replace(/^\/board\/?/,"").replace(/\/$/,"") as Page
  const p = url.searchParams
  return { page: pages.has(page) ? page : "workspaces", workspace: opaque(p.get("workspace")), path: opaque(p.get("path")), root: opaque(p.get("root")), reply: opaque(p.get("reply")), state: opaque(p.get("state")) }
}
export function href(route: Route): string {
  const p = new URLSearchParams()
  for (const k of ["workspace","path","root","reply","state"] as const) if (route[k]) p.set(k, route[k]!)
  return "/board/" + route.page + (p.size ? "?" + p.toString() : "")
}
export function navigate(route: Route, replace = false) {
  const u = href(route)
  if (u === location.pathname + location.search) return
  history[replace ? "replaceState" : "pushState"]({}, "", u)
  dispatchEvent(new PopStateEvent("popstate"))
}
export function useRoute() {
  const [route, setRoute] = useState(parseRoute)
  useEffect(() => {
    const onPop = () => setRoute(parseRoute())
    addEventListener("popstate", onPop); return () => removeEventListener("popstate", onPop)
  }, [])
  return route
}
