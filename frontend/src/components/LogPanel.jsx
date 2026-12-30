import { useEffect, useRef } from 'react'

const TAGS = {
  init: '初始化',
  assistant: '助手',
  tool: '工具',
  tool_result: '工具结果',
  tool_error: '工具错误',
  stderr: '错误输出',
  result: '结果',
  raw: '原始',
  system: '系统',
  event: '事件',
}

function tagLabel(tag) {
  return TAGS[tag] || tag
}

function fmtTime(ts) {
  if (!ts) return ''
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

function fullInput(input) {
  try {
    return JSON.stringify(input)
  } catch {
    return String(input)
  }
}

function summarize(ev) {
  if (ev.type === 'stderr') return [{ tag: 'stderr', text: ev.text, cls: 'red' }]
  const d = ev.line
  if (typeof d === 'string') return [{ tag: 'raw', text: d }]
  if (!d || typeof d !== 'object') return [{ tag: 'raw', text: JSON.stringify(d) }]
  const t = d.type

  if (t === 'system') {
    if (d.subtype === 'init') {
      return [
        {
          tag: 'init',
          text: `model=${d.model || ''} session=${d.session_id || ''} cwd=${d.cwd || ''}`,
          cls: 'dim',
        },
      ]
    }
    return [{ tag: d.subtype || 'system', text: JSON.stringify(d), cls: 'dim' }]
  }
  if (t === 'assistant') {
    return (d.message?.content || [])
      .filter((b) => b && (b.type === 'text' || b.type === 'tool_use'))
      .map((b) =>
        b.type === 'text'
          ? { tag: 'assistant', text: b.text }
          : { tag: 'tool', text: `${b.name} ${fullInput(b.input)}`, cls: 'blue' },
      )
  }
  if (t === 'user') {
    return (d.message?.content || [])
      .filter((b) => b.type === 'tool_result')
      .map((b) => {
        const raw = typeof b.content === 'string' ? b.content : JSON.stringify(b.content)
        return { tag: b.is_error ? 'tool_error' : 'tool_result', text: raw || '', cls: b.is_error ? 'red' : 'dim' }
      })
  }
  if (t === 'result') {
    const text = typeof d.result === 'string' ? d.result : JSON.stringify(d.result)
    return [{ tag: 'result', text: text || '', cls: d.is_error ? 'red' : 'green' }]
  }
  return [{ tag: t || 'event', text: JSON.stringify(d), cls: 'dim' }]
}

export default function LogPanel({ events }) {
  const ref = useRef(null)
  const stick = useRef(true)

  useEffect(() => {
    const el = ref.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [events])

  function onScroll() {
    const el = ref.current
    if (!el) return
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  }

  const rows = []
  let lastKey = null
  events.forEach((ev, i) => {
    const d = ev.line
    const sid = d && typeof d === 'object' ? d.session_id || d.sessionId : null
    const rn = ev.run_no
    const st = ev.stage || ''
    const key = `${rn ?? ''}|${sid ?? ''}|${st}`
    if ((rn != null || sid) && key !== lastKey) {
      const stText = st === 'implement' ? '实现' : st === 'verify' ? '验收' : st
      rows.push(
        <div className="session-sep" key={`s${i}`}>
          第 {rn ?? '?'} 次运行{stText ? ` · ${stText}` : ''}
          {sid ? ` · 会话 ${sid}` : ''}
        </div>,
      )
      lastKey = key
    }
    for (const [j, line] of summarize(ev).entries()) {
      rows.push(
        <div className={`logline ${line.cls || ''}`} key={`${i}-${j}`}>
          <span className="t">{fmtTime(ev.ts)}</span>
          <span className="tag">{tagLabel(line.tag)}</span>
          <span className="txt">{line.text}</span>
        </div>,
      )
    }
  })

  return (
    <div className="logpanel" ref={ref} onScroll={onScroll}>
      {events.length === 0 ? <div className="log-empty">暂无运行日志</div> : rows}
    </div>
  )
}
