import Markdown from './Markdown.jsx'

export function toolSummary(name, input) {
  if (!input || typeof input !== 'object') return name
  const v = input.command || input.file_path || input.path || input.pattern || input.description
  return v ? `${name}: ${String(v).slice(0, 160)}` : name
}

export default function EventItem({ ev }) {
  if (ev.type === 'stderr') return <pre className="ev stderr">{ev.text}</pre>
  const d = ev.line
  if (typeof d === 'string') return <pre className="ev raw">{d}</pre>
  if (!d || typeof d !== 'object') return <pre className="ev raw">{JSON.stringify(d)}</pre>

  if (d.type === 'assistant') {
    const blocks = d.message?.content || []
    return (
      <>
        {blocks.map((b, i) => {
          if (b.type === 'text') return <div key={i} className="ev text"><Markdown>{b.text}</Markdown></div>
          if (b.type === 'tool_use') return <div key={i} className="ev tool">[工具] {toolSummary(b.name, b.input)}</div>
          return null
        })}
      </>
    )
  }
  if (d.type === 'user') {
    const results = (d.message?.content || []).filter((b) => b.type === 'tool_result')
    if (!results.length) return null
    return results.map((b, i) => (
      <details key={i} className="ev toolresult">
        <summary>{b.is_error ? '[工具错误]' : '[工具结果]'}</summary>
        <pre>{typeof b.content === 'string' ? b.content : JSON.stringify(b.content, null, 2)}</pre>
      </details>
    ))
  }
  if (d.type === 'result') {
    const text = typeof d.result === 'string' ? d.result : JSON.stringify(d.result)
    return (
      <div className={`ev result ${d.is_error ? 'error' : ''}`}>
        {d.is_error ? '[出错] ' : '[完成] '}
        {text}
      </div>
    )
  }
  if (d.type === 'stream_event' || d.type === 'system') return null
  return (
    <details className="ev raw">
      <summary>{d.type || 'event'}</summary>
      <pre>{JSON.stringify(d, null, 2).slice(0, 4000)}</pre>
    </details>
  )
}
