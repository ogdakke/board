import { useEffect,useRef,useState } from "react"
const read=(b:Blob)=>new Promise<string>((done,stop)=>{const r=new FileReader();r.onload=()=>done(String(r.result));r.onerror=()=>stop(r.error);r.readAsDataURL(b)})
/** Draws a picture from its bytes. Shows nothing until it is ready, or if it cannot be read. */
export function ImagePreview({source,load,name}:{source:unknown;load:(signal:AbortSignal)=>Promise<Blob>;name:string}){
  const [src,setSrc]=useState<string>(),loader=useRef(load);loader.current=load
  useEffect(()=>{
    const c=new AbortController();setSrc(undefined)
    loader.current(c.signal).then(read).then(url=>{if(!c.signal.aborted)setSrc(url)}).catch(()=>{})
    return()=>c.abort()
  },[source])
  return src?<img src={src} alt={name} onError={()=>setSrc(undefined)}/>:null
}
