import {useState} from "react"
import {Badge} from "./ui/badge"
import {Button} from "./ui/button"
import {Input} from "./ui/input"

/** Mirrors the server's visible label rules before asking it to write. */
export function validLabelKey(key:string){return key.length>0&&key.length<=64&&key!=="constructor"&&key!=="prototype"&&!/^board\./.test(key)&&/^[a-z0-9][a-z0-9_.-]*$/.test(key)}
export function validLabelValue(value:string){if(value.length>256||/[\x00-\x1f\x7f]/.test(value))return false;return true}
const editable=(labels?:Record<string,string>)=>Object.fromEntries(Object.entries(labels??{}).filter(([k,v])=>!k.startsWith("board.")&&typeof v==="string"))

export function LabelFilterBar({labels,onChange,single=false,id="label-filter"}:{labels:string[];onChange:(next:string[])=>void;single?:boolean;id?:string}){
  const [value,setValue]=useState("")
  function add(){
    const next=value.trim();if(!next)return
    onChange(single?[next]:labels.includes(next)?labels:[...labels,next]);setValue("")
  }
  return <div className="label-filter-bar" role="group" aria-label="Label filters">
    {labels.length>0&&<ul className="label-filter-list" aria-label="Active label filters">{labels.map(label=><li key={label}><Badge variant="outline">{label}<button type="button" className="label-chip-remove" aria-label={"Remove label filter "+label} onClick={()=>onChange(labels.filter(x=>x!==label))}>×</button></Badge></li>)}</ul>}
    <div className="label-filter-entry">
      <label htmlFor={id} className="sr-only">Label filter</label>
      <Input id={id} value={value} maxLength={400} placeholder="Filter by label (key or key=value)" onChange={e=>setValue(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();add()}}}/>
      <Button type="button" variant="outline" size="sm" disabled={!value.trim()} onClick={add}>Add filter</Button>
    </div>
  </div>
}

export function LabelEditor({labels,busy,onSave,onCancel,id}:{labels?:Record<string,string>;busy:boolean;onSave:(set:Record<string,string>,unset:string[])=>void;onCancel:()=>void;id:string}){
  const [draft,setDraft]=useState<Record<string,string>>(()=>editable(labels))
  const [key,setKey]=useState(""),[value,setValue]=useState(""),[notice,setNotice]=useState("")
  const entries=Object.entries(draft).sort(([a],[b])=>a<b?-1:a>b?1:0)
  const trimmed=key.trim()
  const keyOk=validLabelKey(trimmed),valueOk=validLabelValue(value),unique=!(trimmed in draft)
  function add(){
    if(!trimmed){setNotice("Enter a label key.");return}
    if(/^board\./.test(trimmed)){setNotice("Labels under board. are reserved except board.author.");return}
    if(!keyOk){setNotice("A label key starts with a lowercase letter or number and uses lowercase letters, numbers, ., _ or - (up to 64).");return}
    if(!valueOk){setNotice("A label value is at most 256 characters with no control characters.");return}
    if(!unique){setNotice("That key already has a label. Remove it first to change it.");return}
    setDraft({...draft,[trimmed]:value});setKey("");setValue("");setNotice("")
  }
  function remove(k:string){setDraft(Object.fromEntries(Object.entries(draft).filter(([x])=>x!==k)));setNotice("")}
  function save(){
    const before=editable(labels),set:Record<string,string>={},unset:string[]=[]
    for(const [k,v] of Object.entries(draft))if(before[k]!==v)set[k]=v
    for(const k of Object.keys(before))if(!(k in draft))unset.push(k)
    if(!Object.keys(set).length&&!unset.length){onCancel();return}
    onSave(set,unset)
  }
  return <div className="label-editor" role="group" aria-label="Edit labels">
    {entries.length>0?<ul className="label-editor-list" aria-label="Labels being edited">{entries.map(([k,v])=><li key={k}><Badge variant="outline">{v?k+": "+v:k}<button type="button" className="label-chip-remove" disabled={busy} aria-label={"Remove label "+k} onClick={()=>remove(k)}>×</button></Badge></li>)}</ul>:<p className="muted text-xs">No labels yet.</p>}
    <div className="label-editor-add">
      <div><label htmlFor={id+"-key"}>Label key</label><Input id={id+"-key"} value={key} maxLength={64} autoComplete="off" placeholder="status" disabled={busy} onChange={e=>{setKey(e.target.value);setNotice("")}} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();add()}}}/></div>
      <div><label htmlFor={id+"-value"}>Label value (optional)</label><Input id={id+"-value"} value={value} maxLength={256} autoComplete="off" placeholder="ready" disabled={busy} onChange={e=>{setValue(e.target.value);setNotice("")}} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();add()}}}/></div>
      <Button type="button" variant="outline" size="sm" disabled={busy} onClick={add}>Add label</Button>
    </div>
    {!!notice&&<p role="status" className="muted text-xs">{notice}</p>}
    <div className="button-row"><Button type="button" size="sm" disabled={busy} onClick={save}>{busy?"Saving…":"Save labels"}</Button><Button type="button" variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button></div>
  </div>
}
