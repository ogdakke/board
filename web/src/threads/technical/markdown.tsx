import { renderToHtml } from "@pierre/words/no-math"
import { createElement, useEffect,useState,type ReactNode,type ComponentType } from "react"
import type {MentionActor} from "../../lib/api"
import {renderMentionText} from "../mention-labels"
import {loadHighlight,loadDiff} from "./loaders"
let LoadedHighlight:ComponentType<{code:string;lang:string;dark:boolean}>|undefined,LoadedDiff:ComponentType<{patch:string;dark:boolean}>|undefined
function CodeRender({code,lang,dark,diff}:{code:string;lang:string;dark:boolean;diff:boolean}){
  const [Highlight,setHighlight]=useState(()=>LoadedHighlight),[Diff,setDiff]=useState(()=>LoadedDiff)
  useEffect(()=>{let active=true;if(diff)loadDiff().then(m=>{LoadedDiff=m.default;if(active)setDiff(()=>m.default)}).catch(()=>{});else loadHighlight().then(m=>{LoadedHighlight=m.default;if(active)setHighlight(()=>m.default)}).catch(()=>{});return()=>{active=false}},[diff])
  if(diff&&Diff)return <Diff patch={code} dark={dark}/>
  if(!diff&&Highlight)return <Highlight code={code} lang={lang} dark={dark}/>
  return <pre tabIndex={0}><code>{code}</code></pre>
}
const tags=new Set(["p","strong","em","del","sub","sup","blockquote","ul","ol","li","table","thead","tbody","tr","th","td","code","br","hr","h1","h2","h3","h4","h5","h6"])
export default function Markdown({source,dark,labels}:{source:string;dark:boolean;labels?:Map<string,MentionActor>}){
  // The renderer's output is parsed into an inert template, not inserted.
  // Emit React text nodes and a fixed allowlist ONLY; no HTML/attribute spreading,
  // links that could leak private data, external image URLs, scripts, IDs or styles.
  // Raw HTML is shown as literal text rather than interpreted.
  if(source.length>10000||/<\/?[a-z!][^>]*>/i.test(source))return <div className="plain-text">{source}</div>
  let content:DocumentFragment
  try{const t=document.createElement("template");t.innerHTML=new TextDecoder().decode(renderToHtml(source,{skipHtml:true}));content=t.content}
  catch{return <div className="plain-text">{source}</div>}
  function walk(node:Node,key:string):ReactNode {
    if(node.nodeType===Node.TEXT_NODE)return node.parentElement?.closest("code,pre")?node.textContent:renderMentionText(node.textContent??"",labels)
    if(!(node instanceof HTMLElement))return null
    const name=node.localName
    if(name==="pre"){
      const c=node.querySelector("code"),lang=c?.className.match(/^language-([a-z0-9_-]+)$/i)?.[1]??"",code=node.textContent??""
      const fallback=<pre tabIndex={0}><code>{code}</code></pre>
      if((lang==="diff"||lang==="patch")&&code.length<=10000&&/^diff --git /m.test(code))return <CodeRender key={key} code={code} lang={lang} dark={dark} diff/>
      if(lang)return <CodeRender key={key} code={code} lang={lang} dark={dark} diff={false}/>
      return <pre key={key} tabIndex={0}><code>{code}</code></pre>
    }
    const children=Array.from(node.childNodes).map((child,i)=>walk(child,key+"."+i))
    if(name==="a")return <span key={key} className="message-link">{children}</span>
    if(name==="img")return <span key={key}>[Image: {node.getAttribute("alt")||"external image omitted"}]</span>
    if(!tags.has(name))return <span key={key}>{children}</span>
    // Message headings must not introduce another document H1.
    const semantic=/^h[1-6]$/.test(name)?"strong":name
    return createElement(semantic,{key},...children)
  }
  return <div className="markdown">{Array.from(content.childNodes).map((n,i)=>walk(n,String(i)))}</div>
}
