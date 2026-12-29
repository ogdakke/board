import {useEffect,useState} from "react"
import {type TokensResult} from "@pierre/highlights/core"
import {syntaxTokens,colorClass} from "./syntax"
export default function Highlight({code,lang,dark}:{code:string;lang:string;dark:boolean}){
  const [tokens,setTokens]=useState<TokensResult|null>(null)
  useEffect(()=>{let active=true;setTokens(null);syntaxTokens(code,lang,dark).then(t=>{if(active)setTokens(t)}).catch(()=>{});return()=>{active=false}},[code,lang,dark])
  return <div className="code-frame"><div className="code-caption">{lang||"Text"} <span className="sr-only">Pierre highlights</span></div><pre tabIndex={0} aria-label="Code block"><code>{tokens?tokens.tokens.map((line,i)=><span key={i}>{line.map((t,j)=><span className={colorClass(t.color,dark)} key={j}>{t.content}</span>)}{i<tokens.tokens.length-1?"\n":""}</span>):code}</code></pre></div>
}
