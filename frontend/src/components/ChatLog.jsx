import { useEffect, useRef, useState } from 'react'
import EventItem from './EventItem.jsx'
import Markdown from './Markdown.jsx'

const STATUS_RE = /\n?\s*STATUS:\s*(COMPLETE|NEEDS_WORK)\s*$/i

function splitStatus(content) {
  const m = content.match(STATUS_RE)
  if (!m) return { body: content, marker: '' }
  return { body: content.replace(STATUS_RE, '').trimEnd(), marker: m[1].toUpperCase() }
}

function answerMeta(content, isLast, taskStatus) {
  const { body, marker } = splitStatus(content)
  if (marker === 'NEEDS_WORK') return { body, cls: 'needs', label: '未完成 · 待继续' }
  if (marker === 'COMPLETE') return { body, cls: 'done', label: '已完成' }
  if (/^(qoder exited with code|qoder reported an error|agent crashed)/m.test(content)) {
    return { body, cls: 'error', label: '出错' }
  }
  if (/Model response interrupted/i.test(content)) return { body, cls: 'stopped', label: '已中断' }
  if (isLast && taskStatus === 'error') return { body, cls: 'error', label: '出错' }
  if (isLast && taskStatus === 'stopped') return { body, cls: 'stopped', label: '已停止' }
  return { body, cls: 'plain', label: '已回复' }
}

export default function ChatLog({ task, messages, events, historyEvents = [] }) {
  const ref = useRef(null)
  const stick = useRef(true)
  const [atBottom, setAtBottom] = useState(true)
  const [liveOpen, setLiveOpen] = useState(true)

  useEffect(() => {
    stick.current = true
    setAtBottom(true)
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [task?.id])

  useEffect(() => {
    const el = ref.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [messages, events])

  function onScroll() {
    const el = ref.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    stick.current = nearBottom
    setAtBottom(nearBottom)
  }

  function scrollToBottom() {
    const el = ref.current
    if (!el) return
    stick.current = true
    setAtBottom(true)
    el.scrollTop = el.scrollHeight
  }

  const visible = messages.filter((m) => !(m.role === 'user' && m.content.startsWith('# 任务\n根据设计稿')))
  const hasInit = task && (task.figma_link || task.layers_name)
  let lastAssistantIdx = -1
  const stageSeq = {}
  const assistantOrder = {}
  visible.forEach((m, i) => {
    if (m.role === 'assistant') {
      lastAssistantIdx = i
      const st = m.stage || ''
      stageSeq[st] = (stageSeq[st] || 0) + 1
      assistantOrder[i] = { seq: stageSeq[st], stage: st }
    }
  })

  return (
    <div className="log-wrap">
      <div className="log" ref={ref} onScroll={onScroll}>
        <div className="thread">
          {hasInit && (
            <div className="init-card">
              <div className="init-row">
                <span className="k">组件</span>
                <span>{task.component}</span>
              </div>
              {task.figma_link && (
                <div className="init-row">
                  <span className="k">Figma</span>
                  <a href={task.figma_link} target="_blank" rel="noreferrer">
                    {task.figma_link}
                  </a>
                </div>
              )}
              {task.layers_name && (
                <div className="init-row">
                  <span className="k">图层</span>
                  <span>{task.layers_name}</span>
                </div>
              )}
            </div>
          )}
          {visible.map((m, idx) => {
            if (m.role !== 'assistant') {
              return (
                <div key={m.id} className="msg user">
                  <div className="content">{m.content}</div>
                </div>
              )
            }
            const isLast = idx === lastAssistantIdx
            const { body, cls, label } = answerMeta(m.content, isLast, task?.status)
            const card = (
              <div className={`final-answer ${cls}`}>
                <div className="final-head">
                  <span>
                    {assistantOrder[idx].stage === 'verify'
                      ? '验收 · '
                      : assistantOrder[idx].stage === 'implement'
                        ? '实现 · '
                        : ''}
                    第 {assistantOrder[idx].seq} 次答复
                  </span>
                  <span className={`final-badge ${cls}`}>{label}</span>
                </div>
                <Markdown>{body}</Markdown>
              </div>
            )
            if (!isLast) return <div key={m.id}>{card}</div>
            return (
              <div key={m.id} className="final-wrap">
                {historyEvents.length > 0 && (
                  <details className="process-block">
                    <summary>
                      执行过程 · {historyEvents.length} 条事件
                      <span>展开 / 收起</span>
                    </summary>
                    <div className="process-body">
                      {historyEvents.map((ev, i) => (
                        <EventItem key={i} ev={ev} />
                      ))}
                    </div>
                  </details>
                )}
                {card}
              </div>
            )
          })}
          {lastAssistantIdx === -1 && historyEvents.length > 0 && (
            <details className="process-block">
              <summary>
                执行过程 · {historyEvents.length} 条事件
                <span>展开 / 收起</span>
              </summary>
              <div className="process-body">
                {historyEvents.map((ev, i) => (
                  <EventItem key={i} ev={ev} />
                ))}
              </div>
            </details>
          )}
          {events.length > 0 && (
            <div className="process-block live-process">
              <button className="process-toggle" onClick={() => setLiveOpen((o) => !o)}>
                <span>执行过程 · 进行中 · {events.length} 条事件</span>
                <span>{liveOpen ? '收起' : '展开'}</span>
              </button>
              {liveOpen && (
                <div className="process-body">
                  {events.map((ev, i) => (
                    <EventItem key={i} ev={ev} />
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {!atBottom && (
        <button className="jump-bottom" onClick={scrollToBottom}>
          回到底部
        </button>
      )}
    </div>
  )
}
