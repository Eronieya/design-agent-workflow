import { useEffect, useState } from 'react'
import { api } from '../api.js'

export default function NewTaskForm({ onCreated }) {
  const [branch, setBranch] = useState('')
  const [component, setComponent] = useState('')
  const [base, setBase] = useState('')
  const [bases, setBases] = useState([])
  const [figma, setFigma] = useState('')
  const [layers, setLayers] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api('/api/branches')
      .then((d) => {
        setBases(d.branches || [])
        setBase((cur) => cur || d.default || (d.branches && d.branches[0]) || '')
      })
      .catch(() => {})
  }, [])

  async function submit(e) {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      const d = await api('/api/tasks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          branch,
          component,
          base_branch: base,
          figma_link: figma,
          layers_name: layers,
        }),
      })
      setComponent('')
      setBranch('')
      setFigma('')
      setLayers('')
      onCreated(d.task)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="new-task" onSubmit={submit}>
      <h3>新建组件</h3>
      <input placeholder="组件名" value={component} onChange={(e) => setComponent(e.target.value)} />
      <input placeholder="分支名" value={branch} onChange={(e) => setBranch(e.target.value)} />
      <label className="base-select">
        <span>基线</span>
        <select
          aria-label="基线分支"
          value={base}
          onChange={(e) => setBase(e.target.value)}
          disabled={bases.length === 0}
        >
          {bases.length === 0 && <option value={base}>{base || '加载分支中…'}</option>}
          {bases.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
      </label>
      <input placeholder="Figma 链接（可选）" value={figma} onChange={(e) => setFigma(e.target.value)} />
      <input placeholder="图层名称（可选）" value={layers} onChange={(e) => setLayers(e.target.value)} />
      <button disabled={busy || !branch || !component}>{busy ? '创建中…' : '创建任务'}</button>
      {err && <pre className="err">{err}</pre>}
    </form>
  )
}
