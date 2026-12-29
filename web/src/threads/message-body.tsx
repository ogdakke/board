import { lazy,Suspense,Component,type ReactNode } from "react"
const Markdown=lazy(()=>import("./technical/markdown"))
class SafeRender extends Component<{source:string;children:ReactNode},{error:boolean}>{
  state={error:false};static getDerivedStateFromError(){return {error:true}}
  render(){return this.state.error?<div className="plain-text">{this.props.source}</div>:this.props.children}
}
export function MessageBody({text,dark}:{text:string;dark:boolean}){
  const plain=<div className="plain-text">{text}</div>
  if(!/[`*_~#\[\]>|]|^[-+\d]+[.) ]/m.test(text))return plain
  return <SafeRender key={text} source={text}><Suspense fallback={plain}><Markdown source={text} dark={dark}/></Suspense></SafeRender>
}
