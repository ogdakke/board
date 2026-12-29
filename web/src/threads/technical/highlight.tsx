import { useEffect,useState } from "react"
import { createHighlighter, type TokensResult } from "@pierre/highlights/core"
import javascript from "@pierre/highlights/langs/javascript"
import typescript from "@pierre/highlights/langs/typescript"
import json from "@pierre/highlights/langs/json"
import shellscript from "@pierre/highlights/langs/shellscript"
import { pierreLight,pierreDark } from "@pierre/highlights/themes"
import lightTheme from "@pierre/theme/pierre-light"
import darkTheme from "@pierre/theme/pierre-dark"
import { colorUtils,normalizeThemeColors } from "@pierre/theming/color"
import "./token-colors.css"
const languages:Record<string,string>={js:"javascript",javascript:"javascript",ts:"typescript",typescript:"typescript",tsx:"typescript",jsx:"javascript",json:"json",sh:"shellscript",bash:"shellscript",shell:"shellscript",shellscript:"shellscript"}
let loader:ReturnType<typeof createHighlighter>|undefined
function highlighter(){return loader??=createHighlighter({langs:[javascript,typescript,json,shellscript],themes:[pierreLight,pierreDark]})}
export default function Highlight({code,lang,dark}:{code:string;lang:string;dark:boolean}){
  const [tokens,setTokens]=useState<TokensResult|null>(null)
  useEffect(()=>{let active=true;setTokens(null);const selected=languages[lang];if(selected&&code.length<=10000) highlighter().then(h=>{if(active)setTokens(h.codeToTokens(code,{lang:selected,theme:dark?"pierre-dark":"pierre-light",tokenizeMaxLineLength:500}))}).catch(()=>{});return()=>{active=false}},[code,lang,dark])
  const theme=normalizeThemeColors(dark?darkTheme:lightTheme)
  const bg=theme.colors?.["editor.background"]??(dark?"#0a0a0a":"#ffffff")
  function colorClass(c?:string){if(!c||!/^#[0-9a-f]{6}$/i.test(c))return undefined;try{const a=colorUtils.relativeLuminance(c),b=colorUtils.relativeLuminance(bg);return a!==null&&b!==null&&colorUtils.contrastRatio(a,b)>=4.5?"syntax-"+c.slice(1).toLowerCase():undefined}catch{return undefined}}
  return <div className="code-frame"><div className="code-caption">{lang||"Text"} <span className="sr-only">Pierre highlights</span></div><pre tabIndex={0} aria-label="Code block"><code>{tokens?tokens.tokens.map((line,i)=><span key={i}>{line.map((t,j)=><span className={colorClass(t.color)} key={j}>{t.content}</span>)}{i<tokens.tokens.length-1?"\n":""}</span>):code}</code></pre></div>
}
