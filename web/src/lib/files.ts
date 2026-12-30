// Only formats every browser draws without running anything. SVG stays a download.
const DRAWN=new Set(["image/png","image/jpeg","image/gif","image/webp"])
const MAX_DRAWN=20*1024*1024
export const drawable=(f:{type:string;size:number})=>DRAWN.has(f.type)&&f.size<=MAX_DRAWN
/** The files being pasted or dropped. Office apps add a picture of copied text; then the text is what was meant. */
export function incomingFiles(data:DataTransfer|null):File[]{
  const files=[...(data?.files??[])]
  if(!data||!files.length)return []
  const html=data.getData("text/html")
  if(html&&new DOMParser().parseFromString(html,"text/html").body.textContent?.trim())return []
  return files
}
/** Pasted pictures are all called image.png, so number the later ones. */
export function distinctNames(have:File[],add:File[]):File[]{
  const used=new Set(have.map(f=>f.name))
  return add.map(f=>{
    const dot=f.name.lastIndexOf("."),stem=dot>0?f.name.slice(0,dot):f.name,end=dot>0?f.name.slice(dot):""
    let name=f.name;for(let n=2;used.has(name);n++)name=`${stem}-${n}${end}`
    used.add(name)
    return name===f.name?f:new File([f],name,{type:f.type,lastModified:f.lastModified})
  })
}
