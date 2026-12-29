import type { ComponentProps } from "react"
import { href, navigate, type Route } from "../lib/routes"
export function RouteLink({to, onClick, ...props}: {to:Route} & Omit<ComponentProps<"a">,"href">) {
  return <a href={href(to)} {...props} onClick={e => {
    onClick?.(e)
    if (!e.defaultPrevented && e.button === 0 && !e.ctrlKey && !e.shiftKey && !e.metaKey && !e.altKey) { e.preventDefault(); navigate(to) }
  }} />
}
