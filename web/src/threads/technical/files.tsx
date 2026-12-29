import { FileTree,useFileTree,useFileTreeSelection } from "@pierre/trees/react"
import { buttonVariants } from "../../components/ui/button"
import type {Attachment} from "../../lib/api"
import { FileSize } from "../../components/common"
export default function Files({files,path}:{files:Attachment[];path:(id:string)=>string}){
  // Attachment filenames are display labels, never paths. A tree is used only
  // for unique single-component safe labels. Otherwise the accessible flat list remains.
  const entries=files.map(f=>f.name)
  const {model}=useFileTree({paths:entries,initialExpansion:"open",search:false})
  const selected=useFileTreeSelection(model)
  const item=files.find(f=>f.name===selected[0])
  return <div className="attachment-tree"><FileTree model={model} aria-label="Attached files" className="attachment-tree-widget"/>{item?<div className="file-selected"><span>{item.name} · <FileSize size={item.size}/></span><a className={buttonVariants({variant:"outline"})} data-slot="button" download href={path(item.id)}>Download</a></div>:<p className="muted text-sm">Choose a file to download.</p>}</div>
}
