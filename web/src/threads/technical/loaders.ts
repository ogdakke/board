// Parallel local chunk loading only for content about to be rendered; no API
// fetch or prefetch of private workspace data.
let md:ReturnType<typeof importMarkdown>|undefined,high:ReturnType<typeof importHighlight>|undefined,diff:ReturnType<typeof importDiff>|undefined
const importMarkdown=()=>import("./markdown"),importHighlight=()=>import("./highlight"),importDiff=()=>import("./diff")
export const loadMarkdown=()=>md??=importMarkdown()
export const loadHighlight=()=>high??=importHighlight()
export const loadDiff=()=>diff??=importDiff()
export function warmTechnical(text:string){if(!/[`*_~#\[\]>|]|^[-+\d]+[.) ]/m.test(text))return;void loadMarkdown().catch(()=>{});if(/^```(?:diff|patch)\b/m.test(text))void loadDiff().catch(()=>{});if(/^```[a-z][a-z0-9_-]*\b/m.test(text.replace(/^```(?:diff|patch)\b/m,"```")))void loadHighlight().catch(()=>{})}
