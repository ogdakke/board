import { render } from 'preact'
import { useState } from 'preact/hooks'
import './style.css'
function Fixture() {
  const [count, setCount] = useState(0)
  return <section><h1>Build fixture</h1><p role="status">{count} selected</p><button type="button" onClick={() => setCount(count + 1)}>Select</button></section>
}
const root = document.getElementById('root')
if (!root) throw new Error('Missing fixture root')
render(<Fixture />, root)
