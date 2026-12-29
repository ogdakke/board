import { useEffect,useState } from "react"
// No private data is persisted, only a bounded visual preference.
export type Theme="system"|"light"|"dark"
function readTheme():Theme {try{const x=localStorage.getItem("board-theme");return x==="light"||x==="dark"?x:"system"}catch{return "system"}}
export function useTheme(){
  const [theme,setTheme]=useState<Theme>(readTheme)
  const [system,setSystem]=useState(()=>matchMedia("(prefers-color-scheme: dark)").matches)
  const dark=theme==="dark"||(theme==="system"&&system)
  useEffect(()=>{const q=matchMedia("(prefers-color-scheme: dark)");const on=()=>setSystem(q.matches);q.addEventListener("change",on);return()=>q.removeEventListener("change",on)},[])
  useEffect(()=>{document.documentElement.classList.toggle("dark",dark);document.documentElement.style.colorScheme=dark?"dark":"light";try{localStorage.setItem("board-theme",theme)}catch{}},[dark,theme])
  return {theme,setTheme,dark}
}
