// A workspace's channels as the tree their paths make. Mirrors the pinned
// Board inspector: `teams/web/deploys` is `deploys` in `web` in `teams`, and
// nothing is left out however deep the path goes.
export type Group={path:string;label:string;channels:string[];groups:Group[]}
export const groupOf=(channel:string)=>channel.slice(0,Math.max(0,channel.lastIndexOf("/")))
export const DEEPEST=8
export function groupsOver(path:string):string[]{
  if(path==="")return[""]
  const parts=path.split("/"),levels=Math.min(parts.length,DEEPEST)
  return [path,...Array.from({length:levels-1},(_,nth)=>parts.slice(0,levels-1-nth).join("/"))]
}
export function nest(channels:readonly string[]):Group[]{
  const at=new Map<string,Group>(),top:Group[]=[]
  const groupAt=(path:string):Group=>{
    const held=at.get(path);if(held)return held
    if(path===""){
      const loose:Group={path,label:"",channels:[],groups:[]}
      at.set(path,loose);return loose
    }
    const parts=path.split("/"),levels=Math.min(parts.length,DEEPEST)
    let under=top
    for(let level=1;level<=levels;level++){
      const here=level===levels?path:parts.slice(0,level).join("/")
      let made=at.get(here)
      if(!made){
        made={path:here,label:level===levels?parts.slice(level-1).join("/"):parts[level-1]!,channels:[],groups:[]}
        at.set(here,made);under.push(made)
      }
      under=made.groups
    }
    return at.get(path)!
  }
  const byName=(a:string,b:string)=>a.localeCompare(b)
  for(const channel of [...channels].sort(byName))groupAt(groupOf(channel)).channels.push(channel)
  const tidy=(group:Group):Group=>{
    const groups=group.groups.map(tidy).sort((a,b)=>byName(a.path,b.path))
    const only=group.channels.length===0&&groups.length===1?groups[0]! : null
    return only?{...only,label:`${group.label}/${only.label}`}:{...group,groups}
  }
  const loose=at.get("")
  return [...(loose?[loose]:[]),...top.map(tidy).sort((a,b)=>byName(a.path,b.path))]
}
export const held=(group:Group):string[]=>[...group.channels,...group.groups.flatMap(held)]
