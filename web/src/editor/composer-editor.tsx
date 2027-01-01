import {useEffect,useLayoutEffect,useRef,useState,useId} from "react"
import {EditorState,TextSelection,type SelectionBookmark,type Transaction} from "prosemirror-state"
import {Slice,Fragment} from "prosemirror-model"
import {EditorView} from "prosemirror-view"
import {history,undo,redo} from "prosemirror-history"
import {keymap} from "prosemirror-keymap"
import {baseKeymap,toggleMark,setBlockType,exitCode} from "prosemirror-commands"
import {wrapInList,splitListItem,liftListItem,sinkListItem} from "prosemirror-schema-list"
import {inputRules,textblockTypeInputRule,wrappingInputRule} from "prosemirror-inputrules"
import {Popover} from "@base-ui/react/popover"
import {IconAt,IconPerson,IconAgent} from "@pierre/icons/beta"
import {Button} from "../components/ui/button"
import {Input} from "../components/ui/input"
import {editorSchema as schema,parse,serialize,sanitizePaste,safeLink,safeHandle,safeActorId} from "./schema"
import {incomingFiles} from "../lib/files"
import {syntaxPlugin} from "./highlights"
import type {BoardApi,MentionActor} from "../lib/api"
import "prosemirror-view/style/prosemirror.css"
import "./editor.css"
// Enter over a selected range replaces it with a new paragraph. ProseMirror's splitBlock
// returns false for a range here, so Enter used to do nothing after selecting text.
function enterOverRange(state:EditorState,dispatch?:(tr:Transaction)=>void){
  const {selection}=state
  if(selection.empty||selection.$from.parent.type.spec.code)return splitListItem(schema.nodes.list_item)(state,dispatch)
  if(dispatch){const tr=state.tr.deleteSelection();tr.split(tr.selection.from);dispatch(tr.scrollIntoView())}
  return true
}
export type EditorProps={id:string;label:string;value:string;onChange:(text:string)=>void;onSubmit:()=>void;onEditLast?:()=>void;readOnly:boolean;disabled:boolean;autoFocus:boolean;dark:boolean;placeholder:string;api:BoardApi;channel?:string}
type Mention={from:number;to:number;query:string;rect:DOMRect}
const mentionKey=(m:Mention)=>`${m.from}:${m.query}`
function active(tr:EditorState,type:string){const {$from}=tr.selection;return $from.parent.type.name===type}
function insideList(state:EditorState){const {$from}=state.selection;for(let i=$from.depth;i>0;i--)if($from.node(i).type.name==="list_item")return true;return false}
export default function ComposerEditor(props:EditorProps){
  const latest=useRef(props);latest.current=props
  const mount=useRef<HTMLDivElement>(null),viewRef=useRef<EditorView|null>(null),last=useRef(props.value),dismissed=useRef("")
  const [mention,setMention]=useState<Mention|null>(null),mentionRef=useRef<Mention|null>(null)
  const [results,setResults]=useState<MentionActor[]>([]),resultsRef=useRef<MentionActor[]>([]),[loading,setLoading]=useState(false),[lookupError,setLookupError]=useState(false),[selected,setSelected]=useState(0),selectedRef=useRef(0)
  const [linkOpen,setLinkOpen]=useState(false),[linkValue,setLinkValue]=useState("")
  const linkBookmark=useRef<SelectionBookmark|null>(null),linkOpenRef=useRef(false),linkInput=useRef<HTMLInputElement>(null)
  const instance=useId(),listId=`${instance}-mentions`
  function openLink(){const v=viewRef.current;if(!v||latest.current.disabled||latest.current.readOnly)return;closeMention();linkBookmark.current=v.state.selection.getBookmark();linkOpenRef.current=true;const href=v.state.selection.$from.marks().find(m=>m.type===schema.marks.link)?.attrs.href;setLinkValue(safeLink(href)??"");setLinkOpen(true)}
  function closeLink(restore=true){const v=viewRef.current,bookmark=linkBookmark.current;linkOpenRef.current=false;linkBookmark.current=null;setLinkOpen(false);setLinkValue("");if(restore&&v){if(bookmark)try{v.dispatch(v.state.tr.setSelection(bookmark.resolve(v.state.doc)).setMeta("addToHistory",false))}catch{}v.focus()}}
  useLayoutEffect(()=>{if(linkOpen){linkInput.current?.focus();linkInput.current?.select()}},[linkOpen])
  useEffect(()=>{if((props.disabled||props.readOnly)&&linkOpenRef.current)closeLink(false)},[props.disabled,props.readOnly])
  function closeMention(){const m=mentionRef.current;if(!m&&!resultsRef.current.length)return;if(m)dismissed.current=mentionKey(m);mentionRef.current=null;setMention(null);resultsRef.current=[];setResults([])}
  function updateMention(view:EditorView){
    const {selection}=view.state,p=latest.current;if(p.readOnly||p.disabled||!selection.empty||selection.$from.parent.type.spec.code){closeMention();return}
    const {$from}=selection;const prefix=$from.parent.textBetween(0,$from.parentOffset,"\uFFFC","\uFFFC"),match=prefix.match(/(?:^|\s)@([\p{L}\p{N}._-]{0,80})$/u)
    if(!match){dismissed.current="";closeMention();return}
    const query=match[1],from=selection.from-query.length-1,previous=mentionRef.current
    let coords;try{coords=view.coordsAtPos(from)}catch{return}
    const next={from,to:selection.from,query,rect:new DOMRect(coords.left,coords.top,Math.max(1,coords.right-coords.left),Math.max(1,coords.bottom-coords.top))}
    if(dismissed.current===mentionKey(next))return
    if(!previous||mentionKey(previous)!==mentionKey(next)){resultsRef.current=[];setResults([]);selectedRef.current=0;setSelected(0)}
    mentionRef.current=next;setMention(next)
  }
  function choose(actor:MentionActor){const view=viewRef.current,m=mentionRef.current;if(!view||!m||latest.current.disabled||latest.current.readOnly||!safeHandle(actor.handle)||!safeActorId(actor.id)||!resultsRef.current.some(a=>a.id===actor.id&&a.handle===actor.handle))return
    const text=view.state.doc.textBetween(m.from,m.to," ");if(text!=="@"+m.query){closeMention();return}
    const node=schema.nodes.mention.create({actorId:actor.id,handle:actor.handle,label:actor.name});let tr=view.state.tr.replaceWith(m.from,m.to,Fragment.fromArray([node,schema.text(" ")]));tr=tr.setSelection(TextSelection.create(tr.doc,m.from+2));closeMention();view.dispatch(tr);view.focus()
  }
  function cycle(n:number){const count=resultsRef.current.length;if(!count)return;selectedRef.current=(selectedRef.current+n+count)%count;setSelected(selectedRef.current)}
  useLayoutEffect(()=>{
    const host=mount.current;if(!host)return
    const plugins=[history(),syntaxPlugin(()=>latest.current.dark),inputRules({rules:[textblockTypeInputRule(/^```([a-z0-9_-]*)\s$/,schema.nodes.code_block,m=>({params:m[1]||"ts"})),wrappingInputRule(/^\s*([-+*])\s$/,schema.nodes.bullet_list)]}),keymap({"Mod-z":undo,"Mod-y":redo,"Mod-Shift-z":redo,"Mod-b":toggleMark(schema.marks.strong),"Mod-i":toggleMark(schema.marks.em),"Mod-`":toggleMark(schema.marks.code),"Mod-Alt-c":(s,d,v)=>(active(s,"code_block")?setBlockType(schema.nodes.paragraph):setBlockType(schema.nodes.code_block,{params:"ts"}))(s,d,v),"Mod-Alt-l":(s,d,v)=>(insideList(s)?liftListItem(schema.nodes.list_item):wrapInList(schema.nodes.bullet_list))(s,d,v),"Shift-Enter":(s,d)=>{if(!d)return true;if(s.selection.$from.parent.type.spec.code){d(s.tr.insertText("\n"));return true}d(s.tr.replaceSelectionWith(schema.nodes.hard_break.create()).scrollIntoView());return true},"Mod-Shift-Enter":exitCode,Enter:enterOverRange,Tab:sinkListItem(schema.nodes.list_item),"Shift-Tab":liftListItem(schema.nodes.list_item)}),keymap(baseKeymap)]
    const view=new EditorView(host,{state:EditorState.create({schema,doc:parse(latest.current.value),plugins}),editable:()=>!latest.current.readOnly&&!latest.current.disabled,attributes:{id:latest.current.id,role:"textbox","aria-label":latest.current.label,"aria-keyshortcuts":"Control+B Meta+B Control+I Meta+I Control+Alt+C Meta+Alt+C Control+Alt+L Meta+Alt+L Control+K Meta+K Control+Enter Meta+Enter","aria-multiline":"true","aria-placeholder":latest.current.placeholder,"data-placeholder":latest.current.placeholder,"aria-readonly":String(latest.current.readOnly),spellcheck:"true"},// The composer around this editor takes the files; here they only must not become text.
      handlePaste:(_v,e)=>incomingFiles(e.clipboardData).length>0,handleDrop:(_v,e)=>!!e.dataTransfer?.files.length,transformPastedHTML:sanitizePaste,clipboardTextParser(text){return Slice.maxOpen(parse(text).content)},handleDOMEvents:{click(_v,event){if((event.target as HTMLElement)?.closest?.("a")){event.preventDefault();return true}return false},blur(){setTimeout(()=>{if(!viewRef.current?.hasFocus()&&!document.activeElement?.closest(".mention-popup"))closeMention()},0);return false}},handleKeyDown(v,e){
      if(e.isComposing||v.composing||e.keyCode===229)return false
      if(linkOpenRef.current&&e.key==="Escape"){closeLink();return true}
      if(latest.current.readOnly||latest.current.disabled)return false
      if(mentionRef.current){if(e.key==="ArrowDown"){cycle(1);return true}if(e.key==="ArrowUp"){cycle(-1);return true}if(e.key==="Escape"){closeMention();return true}if(e.key==="Enter"){if(!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&resultsRef.current[selectedRef.current])choose(resultsRef.current[selectedRef.current]);else closeMention();return true}}
      if(e.key==="ArrowUp"&&!e.metaKey&&!e.ctrlKey&&!e.altKey&&!e.shiftKey&&v.state.doc.textContent.length===0&&latest.current.onEditLast){latest.current.onEditLast();return true}
      // Enter sends, Shift+Enter breaks, Mod+Enter still sends; composition never submits.
      // Ported from pinned Board inspector composer.tsx:187-223.
      if(e.key==="Enter"){const mod=e.metaKey||e.ctrlKey;if(mod&&!e.shiftKey&&!e.altKey){if(!latest.current.readOnly&&!latest.current.disabled)latest.current.onSubmit();return true}if(!mod&&!e.shiftKey&&!e.altKey){if(insideList(v.state))return false;e.preventDefault();if(!latest.current.readOnly&&!latest.current.disabled)latest.current.onSubmit();return true}}
      if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){if(linkOpenRef.current)linkInput.current?.focus();else openLink();return true}return false
    },dispatchTransaction(tr){const current=viewRef.current;if(!current)return;if(tr.docChanged&&(latest.current.readOnly||latest.current.disabled))return;if(linkBookmark.current&&tr.docChanged)linkBookmark.current=linkBookmark.current.map(tr.mapping);const next=current.state.apply(tr);current.updateState(next);if(tr.docChanged){const value=serialize(next.doc);last.current=value;latest.current.onChange(value)}if(tr.docChanged||tr.selectionSet)updateMention(current)}})
    viewRef.current=view;if(latest.current.autoFocus)view.focus();return()=>{viewRef.current=null;view.destroy()}
  },[])
  useEffect(()=>{const v=viewRef.current;if(!v)return;v.setProps({editable:()=>!props.readOnly&&!props.disabled,attributes:{id:props.id,role:"textbox","aria-label":props.label,"aria-keyshortcuts":"Control+B Meta+B Control+I Meta+I Control+Alt+C Meta+Alt+C Control+Alt+L Meta+Alt+L Control+K Meta+K Control+Enter Meta+Enter","aria-multiline":"true","aria-readonly":String(props.readOnly),"aria-disabled":String(props.disabled),"aria-placeholder":props.placeholder,"data-placeholder":props.placeholder,"data-empty":String(v.state.doc.textContent.length===0),"data-locked":String(props.readOnly||props.disabled),...(props.readOnly?{readonly:""}:{}),...(mention?{"aria-controls":listId,"aria-haspopup":"listbox",...(results[selected]?{"aria-activedescendant":`${listId}-${selected}`}:{})}:{})}});if(props.readOnly||props.disabled)closeMention();if(props.value!==last.current){const next=parse(props.value);last.current=props.value;v.dispatch(v.state.tr.replaceWith(0,v.state.doc.content.size,next.content).setMeta("addToHistory",false))}},[props.value,props.readOnly,props.disabled,props.dark,props.label,props.placeholder,mention,results,selected,listId])
  const canLookup=!!props.channel&&props.api.can("actors")
  useEffect(()=>{if(!mention||!canLookup||!props.channel){setLoading(false);return}const c=new AbortController();let active=true;setLoading(true);setLookupError(false);const timer=setTimeout(()=>{props.api.actors(c.signal,props.channel!,mention.query).then(rows=>{if(active&&!c.signal.aborted){resultsRef.current=rows;setResults(rows);selectedRef.current=0;setSelected(0)}}).catch(()=>{if(active&&!c.signal.aborted){setLookupError(true);resultsRef.current=[];setResults([])}}).finally(()=>{if(active&&!c.signal.aborted)setLoading(false)})},140);return()=>{active=false;c.abort();clearTimeout(timer)}},[mention?.query,mention?.from,canLookup,props.channel,props.api])
  const lock=props.disabled||props.readOnly
  function addLink(){const v=viewRef.current,href=safeLink(linkValue),bookmark=linkBookmark.current;if(!v||lock||!href||!bookmark)return;let selection;try{selection=bookmark.resolve(v.state.doc)}catch{closeLink();return}const {from,to,empty}=selection;let tr=v.state.tr.setSelection(selection);if(empty){tr=tr.insertText(href,from).addMark(from,from+href.length,schema.marks.link.create({href}));tr=tr.setSelection(TextSelection.create(tr.doc,from+href.length))}else tr=tr.addMark(from,to,schema.marks.link.create({href}));linkBookmark.current=null;linkOpenRef.current=false;v.dispatch(tr);setLinkOpen(false);setLinkValue("");v.focus()}
  return <div className="board-editor"><div ref={mount} className="editor-host"/>
    {linkOpen&&<div className="editor-link-form"><Input ref={linkInput} aria-label="Link address" placeholder="https://…" value={linkValue} onChange={e=>setLinkValue(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();addLink()}if(e.key==="Escape"){e.preventDefault();e.stopPropagation();closeLink()}}}/><Button type="button" size="sm" onClick={addLink} disabled={!safeLink(linkValue)||lock}>Add link</Button></div>}
    <Popover.Root open={!!mention} onOpenChange={open=>{if(!open)closeMention()}} modal={false}><Popover.Portal><Popover.Positioner anchor={()=>({getBoundingClientRect:()=>mentionRef.current?.rect??new DOMRect(),contextElement:viewRef.current?.dom})} side="bottom" align="start" sideOffset={5} collisionPadding={8} className="mention-positioner"><Popover.Popup aria-label="Mention suggestions" className="mention-popup" initialFocus={false} finalFocus={false}><div className="mention-heading"><IconAt size={16} aria-hidden="true"/> Mention</div><div role="listbox" aria-label="Mention people and agents" id={listId}>{!canLookup?<p role="status">Mentions unavailable in this workspace.</p>:loading?<p role="status">Searching…</p>:lookupError?<p role="status">Could not search mentions.</p>:results.length===0?<p role="status">No matching actors.</p>:results.map((a,i)=><div key={a.id} role="option" id={`${listId}-${i}`} aria-selected={i===selected} className="mention-option" onMouseDown={e=>e.preventDefault()} onClick={()=>choose(a)}>{a.kind==="agent"?<IconAgent aria-hidden="true"/>:<IconPerson aria-hidden="true"/>}<span><strong>{a.name}</strong><small>@{a.handle}</small></span></div>)}</div></Popover.Popup></Popover.Positioner></Popover.Portal></Popover.Root>
  </div>
}
