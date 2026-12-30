import { useEffect, useRef, useState } from 'react'
import { api, clientId } from './api.js'
import { originLabel, stageLabel, statusLabel } from './labels.js'
import NewTaskForm from './components/NewTaskForm.jsx'
import ChatLog from './components/ChatLog.jsx'
import Composer from './components/Composer.jsx'
import ConnectionTest from './components/ConnectionTest.jsx'
import SetupWizard from './components/SetupWizard.jsx'
import LogPanel from './components/LogPanel.jsx'

function MainApp() {
  const [tasks, setTasks] = useState([])
  const [sel, setSel] = useState(null)
  const [detail, setDetail] = useState(null)
  const [events, setEvents] = useState([])
  const [historyEvents, setHistoryEvents] = useState([])
  const [status, setStatus] = useState('idle')
  const [connected, setConnected] = useState(true)
  const [tab, setTab] = useState('chat')
  const selRef = useRef(null)

  async function loadTasks(selectId) {
    const d = await api('/api/tasks')
    setTasks(d.tasks)
    if (selectId) setSel(selectId)
    else setSel((cur) => cur || d.tasks[0]?.id || null)
  }

  async function refresh(id) {
    const target = id || selRef.current
    if (!target) return
    const d = await api(`/api/tasks/${target}`)
    if (target !== selRef.current) return
    setDetail(d)
    setStatus(d.task.status)
    setTasks((prev) => prev.map((t) => (t.id === d.task.id ? d.task : t)))
    if (d.task.status !== 'running') {
      api(`/api/tasks/${target}/events/history`)
        .then((h) => {
          if (target === selRef.current) setHistoryEvents(h.events || [])
        })
        .catch(() => {})
    } else {
      setHistoryEvents([])
    }
  }

  useEffect(() => {
    loadTasks()
  }, [])

  useEffect(() => {
    selRef.current = sel
    if (!sel) return
    setDetail(null)
    setEvents([])
    setHistoryEvents([])
    refresh(sel)
    const es = new EventSource(`/api/tasks/${sel}/events?client_id=${encodeURIComponent(clientId())}`)
    es.onopen = () => {
      setConnected(true)
      refresh(sel)
    }
    es.onerror = () => setConnected(false)
    es.onmessage = (e) => {
      let ev
      try {
        ev = JSON.parse(e.data)
      } catch {
        return
      }
      if (ev.type === 'status') setStatus(ev.status)
      else if (ev.type === 'done') {
        setStatus(ev.status)
        setEvents([])
        refresh(sel)
      } else if (ev.type === 'raw' || ev.type === 'stderr') {
        setEvents((prev) => [...prev.slice(-399), ev])
      }
    }
    return () => {
      es.close()
    }
  }, [sel])

  const task = detail?.task
  const messages = detail?.messages || []

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">组件开发工作台</div>
        <NewTaskForm onCreated={(t) => loadTasks(t.id)} />
        <div className="tasks">
          {tasks.map((t) => (
            <button key={t.id} className={`task-item ${t.id === sel ? 'active' : ''}`} onClick={() => setSel(t.id)}>
              <span className="task-name">{t.component}</span>
              <span className="task-meta">
                <span className={`dot ${t.status}`} />
                {t.branch}
              </span>
            </button>
          ))}
        </div>
        <ConnectionTest />
      </aside>

      <main className="main">
        {!connected && <div className="offline">连接已断开，正在重连…</div>}
        {!task ? (
          <div className="empty">在左侧创建组件任务开始。</div>
        ) : (
          <>
            <header className="task-header">
              <div className="head-left">
                <div className="title">{task.component}</div>
                <div className="meta">
                  <span className={`status ${status}`}>{statusLabel(status)}</span>
                  {task.pipeline ? <span className={`stage-pill ${task.stage || ''}`}>{stageLabel(task.stage)}</span> : null}
                  <span>分支：{task.branch}</span>
                  <span>来源：{originLabel(task.branch_origin)}</span>
                  <span>会话：{task.session_id || '-'}</span>
                  <span className="path">工作区：{task.worktree}</span>
                </div>
              </div>
              <div className="tabs">
                <button className={`tab ${tab === 'chat' ? 'on' : ''}`} onClick={() => setTab('chat')}>
                  对话
                </button>
                <button className={`tab ${tab === 'log' ? 'on' : ''}`} onClick={() => setTab('log')}>
                  日志
                </button>
              </div>
            </header>
            {tab === 'chat' ? (
              <ChatLog task={task} messages={messages} events={events} historyEvents={historyEvents} />
            ) : (
              <LogPanel events={events.length ? events : historyEvents} />
            )}
            <Composer
              key={task.id}
              taskId={task.id}
              status={status}
              onSent={() => {
                setStatus('running')
                setTasks((prev) => prev.map((t) => (t.id === task.id ? { ...t, status: 'running' } : t)))
                refresh(task.id)
              }}
            />
          </>
        )}
      </main>
    </div>
  )
}

export default function App() {
  const [configured, setConfigured] = useState(null)

  useEffect(() => {
    fetch('/api/setup/status')
      .then((r) => r.json())
      .then((d) => setConfigured(!!d.configured))
      .catch(() => setConfigured(true))
  }, [])

  if (configured === null) return null
  if (configured === false) return <SetupWizard />
  return <MainApp />
}
