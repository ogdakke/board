import {useEffect,useState,Component,type ReactNode,type ComponentType} from "react"
import type {BoardApi} from "../lib/api"
import type {MentionActor} from "../lib/api"
import {useMentionLabels,renderMentionText} from "./mention-labels"
import {loadMarkdown,warmTechnical} from "./technical/loaders"
type MarkdownProps={source:string;dark:boolean;labels?:Map<string,MentionActor>}
let LoadedMarkdown:ComponentType<MarkdownProps>|undefined
class SafeRender extends Component<{source:string;children:ReactNode},{error:boolean}>{
  state={error:false};static getDerivedStateFromError(){return {error:true}}
  render(){return this.state.error?<div className="plain-text">{this.props.source}</div>:this.props.children}
}
export function MessageBody({text,dark,api,channel}:{text:string;dark:boolean;api?:BoardApi;channel?:string}){
  const labels=useMentionLabels(text,api,channel),rich=/[`*_~#\[\]>|]|^[-+\d]+[.) ]/m.test(text),[Markdown,setMarkdown]=useState<ComponentType<MarkdownProps>|undefined>(()=>LoadedMarkdown)
  useEffect(()=>{if(!rich)return;let active=true;warmTechnical(text);loadMarkdown().then(m=>{LoadedMarkdown=m.default;if(active)setMarkdown(()=>m.default)}).catch(()=>{});return()=>{active=false}},[rich,text])
  const plain=<div className="plain-text">{renderMentionText(text,labels)}</div>
  if(!rich||!Markdown)return plain
  return <SafeRender key={text} source={text}><Markdown source={text} dark={dark} labels={labels}/></SafeRender>
}
