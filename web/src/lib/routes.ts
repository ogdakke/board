import { useEffect, useState } from "react"
export type Page = "sign-in" | "workspaces" | "channel" | "thread" | "inbox" | "search" | "tasks" | "task" | "settings"
const pages = new Set<Page>(["sign-in","workspaces","channel","thread","inbox","search","tasks","task","settings"])
export type Route = { page: Page; workspace?: string; path?: string; root?: string; reply?: string; state?: string; grantActor?: string }
function opaque(s: string | null): string | undefined { return s && s.length <= 512 && !/[\x00-\x1f\x7f]/.test(s) ? s : undefined }
export function parseRoute(url = new URL(location.href)): Route {
  const page = url.pathname.replace(/^\/board\/?/,"").replace(/\/$/,"") as Page
  const p = url.searchParams
  const grantActor = page === "settings" && p.getAll("grantActor").length===1 && /^[A-Za-z0-9._~:-]{1,128}$/.test(p.get("grantActor")??"") ? p.get("grantActor")! : undefined
  return { page: pages.has(page) ? page : "workspaces", workspace: opaque(p.get("workspace")), path: opaque(p.get("path")), root: opaque(p.get("root")), reply: opaque(p.get("reply")), state: opaque(p.get("state")), grantActor }
}
export function href(route: Route): string {
  const p = new URLSearchParams()
  for (const k of ["workspace","path","root","reply","state","grantActor"] as const) if (route[k]) p.set(k, route[k]!)
  return "/board/" + route.page + (p.size ? "?" + p.toString() : "")
}
export function navigate(route: Route, replace = false) {
  const u = href(route)
  if (u === location.pathname + location.search) return
  history[replace ? "replaceState" : "pushState"]({}, "", u)
  dispatchEvent(new PopStateEvent("popstate"))
}
const grantReturnKey="plasma-grant-return-v1"
const grantReturnId=(s:unknown):s is string=>typeof s==="string"&&/^[A-Za-z0-9._~:-]{1,128}$/.test(s)
// Only a same-tab exact internal locator survives Google sign-in. Never store
// callback URLs, credentials, requested scopes, confirmation or mutations.
export function rememberGrantReturn(route:Route){
  try{
    sessionStorage.removeItem(grantReturnKey)
    if(route.page==="settings"&&grantReturnId(route.workspace)&&grantReturnId(route.grantActor))sessionStorage.setItem(grantReturnKey,JSON.stringify({workspace:route.workspace,grantActor:route.grantActor,expiresAt:Date.now()+600_000}))
  }catch{}
}
export function clearGrantReturn(){try{sessionStorage.removeItem(grantReturnKey)}catch{}}
export function consumeGrantReturn(workspaceIds:string[]):Route|null{
  try{
    const raw=sessionStorage.getItem(grantReturnKey);sessionStorage.removeItem(grantReturnKey)
    if(!raw||raw.length>512)return null
    const item=JSON.parse(raw),now=Date.now()
    if(!item||Object.keys(item).length!==3||!grantReturnId(item.workspace)||!grantReturnId(item.grantActor)||!Number.isSafeInteger(item.expiresAt)||item.expiresAt<=now||item.expiresAt>now+600_000||!workspaceIds.includes(item.workspace))return null
    return {page:"settings",workspace:item.workspace,grantActor:item.grantActor}
  }catch{return null}
}
export function useRoute() {
  const [route, setRoute] = useState(parseRoute)
  useEffect(() => {
    const onPop = () => setRoute(parseRoute())
    addEventListener("popstate", onPop); return () => removeEventListener("popstate", onPop)
  }, [])
  return route
}
