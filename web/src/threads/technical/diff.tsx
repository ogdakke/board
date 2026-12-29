import { PatchDiff } from "@pierre/diffs/react"
// Pinned patches backend is used for word-level diff marks; no network/file loading.
// This is a read-only rendering of the text supplied by an authorized message.
export default function Diff({patch,dark}:{patch:string;dark:boolean}){
  return <div className="diff-frame"><div className="code-caption">Diff <span className="sr-only">Pierre diffs</span></div><PatchDiff patch={patch} disableWorkerPool options={{theme:dark?"pierre-dark":"pierre-light",themeType:dark?"dark":"light",diffStyle:"unified",overflow:"wrap",preferredHighlighter:"highlights",parseDiffOptions:{preferredDiffLib:"@pierre/patches"},tokenizeMaxLineLength:500,tokenizeMaxLength:10000}}/></div>
}
