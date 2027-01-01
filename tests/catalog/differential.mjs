// Differential vectors from the pinned @vercel/board source (4909290). The
// native black-box test consumes vectors.json; this script checks it still
// matches the pinned TypeScript functions exactly.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const upstream = process.argv[2] || process.env.BOARD_UPSTREAM
if (!upstream) throw new Error('usage: node differential.mjs <pinned vercel/board checkout> [--write]')
const root = resolve(upstream)
const files = await import(pathToFileURL(resolve(root, 'packages/board/src/contract/files.ts')).href)
const ranges = await import(pathToFileURL(resolve(root, 'packages/board/src/server/byte-range.ts')).href)

const NAMES = [
  '.npmrc', 'config/.envrc', 'invoice\u202efdp.exe', 'shot\u200b.png', 'two\u2028lines.png',
  'screens/after fix.png', 'config\\nested\\shot.png', '  a\tb  ', '', '   ', 'a/b/',
  '😀'.repeat(127), 'x'.repeat(300), '..', '.', '/', 'file\u0000name', 'evil\r\nheader',
]
const MEDIA = [
  'Video/MP4; codecs=avc1', ' IMAGE/PNG ', 'application/x-custom.v1+json', 'not a type',
  'text/plain/extra', 'text/plain;charset=utf-8', 'image/svg+xml', 'text/HTML', 'a/b',
]
const RANGE_CASES = []
for (const size of [10, 0]) {
  for (const header of [
    'bytes=0-1', 'BYTES=5-', 'bytes=-3', 'bytes=10-', 'bytes=0-1,4-5', 'lines=0-1',
    'bytes=5-2', 'bytes=-', 'bytes= 0-1', 'bytes=0-999', 'bytes=-999', 'bytes=2-2',
    'bytes=00-01', 'bytes=1-0', 'bytes=-0', 'bytes=0-0', 'bytes=x',
  ]) {
    const answer = ranges.byteRange(header, size)
    const value = answer === null ? { kind: 'full' } : answer === 'unsatisfiable' ? { kind: 'unsatisfiable' } : { kind: 'range', start: answer.start, end: answer.end }
    RANGE_CASES.push({ size, header, value })
  }
}
const vector = {
  names: NAMES.map((input) => {
    const name = files.fileName(input)
    return { input, name, problem: files.fileNameProblem(name) ?? null }
  }),
  media: MEDIA.map((input) => ({ input, type: files.mediaType(input) })),
  ranges: RANGE_CASES,
}
const target = new URL('./vectors.json', import.meta.url)
if (process.argv.includes('--write')) {
  writeFileSync(target, JSON.stringify(vector, null, 2) + '\n')
} else {
  assert.deepEqual(JSON.parse(readFileSync(target, 'utf8')), vector)
}
console.log(`Attachment vectors match pinned Board: ${vector.names.length} names, ${vector.media.length} media, ${vector.ranges.length} ranges`)
