import { useRef, useState } from 'react'
import { api } from '../api.js'

export default function Composer({ taskId, status, onSent }) {
  const [input, setInput] = useState('')
  const [attachments, setAttachments] = useState([])
  const [err, setErr] = useState('')
  const [sending, setSending] = useState(false)
  const taRef = useRef(null)
  const running = status === 'running'

  function autoResize() {
    const ta = taRef.current
    if (!ta) return
    ta.style.height = 'auto'
    ta.style.height = Math.min(ta.scrollHeight, 200) + 'px'
  }

  async function send() {
    const content = input.trim()
    if (!content || running || sending) return
    setSending(true)
    const atts = attachments.map((a) => a.path)
    setInput('')
    setAttachments([])
    setErr('')
    if (taRef.current) taRef.current.style.height = 'auto'
    try {
      await api(`/api/tasks/${taskId}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content, attachments: atts }),
      })
      onSent()
    } catch (e) {
      setErr(e.message)
    } finally {
      setSending(false)
    }
  }

  async function onFiles(e) {
    const files = Array.from(e.target.files || [])
    e.target.value = ''
    for (const f of files) {
      const fd = new FormData()
      fd.append('file', f)
      try {
        const r = await api(`/api/tasks/${taskId}/attachments`, { method: 'POST', body: fd })
        setAttachments((prev) => [...prev, r])
      } catch (e2) {
        setErr(e2.message)
      }
    }
  }

  async function stop() {
    try {
      await api(`/api/tasks/${taskId}/stop`, { method: 'POST' })
    } catch (e) {
      setErr(e.message)
    }
  }

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div className="composer-wrap">
      <div className="composer">
        {err && <pre className="err">{err}</pre>}
        {attachments.length > 0 && (
          <div className="chips">
            {attachments.map((a) => (
              <button
                key={a.path}
                className="chip"
                title="remove"
                onClick={() => setAttachments((prev) => prev.filter((x) => x.path !== a.path))}
              >
                {a.name} ×
              </button>
            ))}
          </div>
        )}
        <textarea
          ref={taRef}
          rows={1}
          placeholder="描述组件或粘贴设计稿链接…"
          value={input}
          onChange={(e) => {
            setInput(e.target.value)
            autoResize()
          }}
          onKeyDown={onKeyDown}
        />
        <div className="actions">
          <label className="attach">
            添加附件
            <input type="file" multiple onChange={onFiles} />
          </label>
          {running ? (
            <button className="stop" onClick={stop}>
              停止
            </button>
          ) : (
            <button className="send" onClick={send} disabled={!input.trim() || sending}>
              发送
            </button>
          )}
        </div>
      </div>
      <div className="composer-hint">Enter 发送 · Shift+Enter 换行</div>
    </div>
  )
}
