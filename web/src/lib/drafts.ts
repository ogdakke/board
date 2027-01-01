const PREFIX="board.draft:"
const OWNER="board.draft-actor"
export type DraftOwner={actorId:string;workspaceId:string}
function storageKey(owner:DraftOwner,place:string){
  return `${PREFIX}${encodeURIComponent(owner.actorId)}:${encodeURIComponent(owner.workspaceId)}:${place}`
}
export function readDraft(owner:DraftOwner,place:string){try{return sessionStorage.getItem(storageKey(owner,place))??""}catch{return ""}}
const DRAFT_EVENT="board-draft-change"
export function writeDraft(owner:DraftOwner,place:string,text:string,announce=false){
  try{if(text)sessionStorage.setItem(storageKey(owner,place),text);else sessionStorage.removeItem(storageKey(owner,place))}catch{}
  if(announce&&typeof window!=="undefined")window.dispatchEvent(new CustomEvent(DRAFT_EVENT,{detail:{owner:{...owner},place,text}}))
}
export function onDraftChange(listener:(owner:DraftOwner,place:string,text:string)=>void){
  const handler=(event:Event)=>{const detail=(event as CustomEvent<{owner:DraftOwner;place:string;text:string}>).detail;if(detail)listener(detail.owner,detail.place,detail.text)}
  window.addEventListener(DRAFT_EVENT,handler)
  return()=>window.removeEventListener(DRAFT_EVENT,handler)
}
/** Remove every draft owned by this app, including the remembered session actor. */
export function clearDrafts(){try{for(let i=sessionStorage.length-1;i>=0;i--){const key=sessionStorage.key(i);if(key?.startsWith(PREFIX))sessionStorage.removeItem(key)}sessionStorage.removeItem(OWNER)}catch{}}
/** Drafts never cross accounts, even when a different actor replaces the session in this tab. */
export function syncDraftActor(actorId:string){try{const previous=sessionStorage.getItem(OWNER);if(previous&&previous!==actorId)clearDrafts();sessionStorage.setItem(OWNER,actorId)}catch{}}
