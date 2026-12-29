import {createHighlighter,type TokensResult} from "@pierre/highlights/core"
import javascript from "@pierre/highlights/langs/javascript"
import typescript from "@pierre/highlights/langs/typescript"
import json from "@pierre/highlights/langs/json"
import shellscript from "@pierre/highlights/langs/shellscript"
import {pierreLight,pierreDark} from "@pierre/highlights/themes"
import lightTheme from "@pierre/theme/pierre-light"
import darkTheme from "@pierre/theme/pierre-dark"
import {colorUtils,normalizeThemeColors} from "@pierre/theming/color"
import "./token-colors.css"
const languages:Record<string,string>={js:"javascript",javascript:"javascript",ts:"typescript",typescript:"typescript",tsx:"typescript",jsx:"javascript",json:"json",sh:"shellscript",bash:"shellscript",shell:"shellscript",shellscript:"shellscript"}
let loader:ReturnType<typeof createHighlighter>|undefined
let classes=new Map<string,string|undefined>()
export async function syntaxTokens(code:string,lang:string,dark:boolean):Promise<TokensResult|null>{const selected=languages[lang];if(!selected||code.length>10000)return null;const h=await (loader??=createHighlighter({langs:[javascript,typescript,json,shellscript],themes:[pierreLight,pierreDark]}));return h.codeToTokens(code,{lang:selected,theme:dark?"pierre-dark":"pierre-light",tokenizeMaxLineLength:500})}
export function colorClass(c:string|undefined,dark:boolean){if(!c||!/^#[0-9a-f]{6}$/i.test(c))return undefined;const k=String(dark)+c;if(classes.has(k))return classes.get(k);let result:string|undefined;try{const theme=normalizeThemeColors(dark?darkTheme:lightTheme),bg=theme.colors?.["editor.background"]??(dark?"#0a0a0a":"#ffffff"),a=colorUtils.relativeLuminance(c),b=colorUtils.relativeLuminance(bg);if(a!==null&&b!==null&&colorUtils.contrastRatio(a,b)>=4.5)result="syntax-"+c.slice(1).toLowerCase()}catch{}classes.set(k,result);return result}
