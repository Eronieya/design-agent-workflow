import { useEffect, useState } from 'react'
import { stageLabel, statusLabel } from '../labels.js'
import LogPanel from './LogPanel.jsx'

function fmtSec(n) {
  if (n == null || !Number.isFinite(n)) return '-'
  const h = Math.floor(n / 3600)
  const m = Math.floor((n % 3600) / 60)
  const s = Math.floor(n % 60)
  const parts = [h ? `${h}h` : '', m ? `${m}m` : '', `${s}s`].filter(Boolean)
  return parts.length ? parts.join(' ') : '0s'
}

function fmtTime(iso) {
  if (!iso) return '-'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '-'
  return d.toLocaleTimeString('zh-CN', { hour12: false })
}

export default function Admin() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [logTask, setLogTask] = useState(null)
  const [logEvents, setLogEvents] = useState([])

  useEffect(() => {
    if (!logTask) return
    setLogEvents([])
    const es = new EventSource(`/api/admin/tasks/${logTask.id}/events`)
    es.onmessage = (e) => {
      let ev
      try {
        ev = JSON.parse(e.data)
      } catch {
        return
      }
      if (ev.type === 'done') load()
      else if (ev.type === 'raw' || ev.type === 'stderr') setLogEvents((prev) => [...prev, ev])
    }
    return () => es.close()
  }, [logTask?.id])

  async function load() {
    try {
      const res = await fetch('/api/admin/overview')
      if (!res.ok) throw new Error((await res.text()) || res.statusText)
      setData(await res.json())
      setErr('')
    } catch (e) {
      setErr(e.message)
    }
  }

  useEffect(() => {
    load()
    const t = setInterval(load, 2000)
    return () => clearInterval(t)
  }, [])

  async function stop(id) {
    try {
      await fetch(`/api/admin/tasks/${id}/stop`, { method: 'POST' })
    } catch {
      /* ignore */
    }
    load()
  }

  if (!data) {
    return (
      <div className="admin">
        <h2>服务状态总览</h2>
        <pre className="err">{err || '加载中...'}</pre>
        <p className="admin-hint">此页仅本机 localhost 可访问。</p>
      </div>
    )
  }

  const nowTs = Date.parse(data.now)

  return (
    <div className="admin">
      <div className="admin-head">
        <h2>服务状态总览</h2>
        <span className="admin-hint">仅本机 localhost 可访问 · 每 2s 自动刷新</span>
      </div>
      {err && <pre className="err">{err}</pre>}
      <div className="admin-stats">
        <div className="stat">
          <span className="num">{data.running}</span>
          <span className="lbl">运行中</span>
        </div>
        <div className="stat">
          <span className="num">{data.tasks.length}</span>
          <span className="lbl">任务总数</span>
        </div>
        <div className="stat">
          <span className="num">{data.clients}</span>
          <span className="lbl">客户端</span>
        </div>
        <div className="stat">
          <span className="num">{data.watchers}</span>
          <span className="lbl">在线页面连接</span>
        </div>
        <div className="stat">
          <span className="num">{data.pid}</span>
          <span className="lbl">后端 PID</span>
        </div>
        <div className="stat">
          <span className="num">{fmtSec(data.uptime_sec)}</span>
          <span className="lbl">运行时长</span>
        </div>
      </div>

      <table className="adm-table">
        <thead>
          <tr>
            <th>状态</th>
            <th>阶段</th>
            <th>耗时</th>
            <th>组件</th>
            <th>分支</th>
            <th>客户端</th>
            <th>session</th>
            <th>事件</th>
            <th>在线页面</th>
            <th>进程</th>
            <th>最近事件</th>
            <th></th>
            <th>日志</th>
          </tr>
        </thead>
        <tbody>
          {data.tasks.map((t) => (
            <tr
              key={t.id}
              className={`adm-row ${logTask?.id === t.id ? 'selected' : ''}`}
              onClick={() => setLogTask(logTask?.id === t.id ? null : t)}
            >
              <td>
                <span className={`status ${t.status}`}>
                  {t.run ? statusLabel(t.run.stopping ? 'stopping' : 'running') : statusLabel(t.status)}
                </span>
              </td>
              <td
                title={
                  t.stages?.length
                    ? t.stages
                        .map((s) => `${stageLabel(s.stage)}${s.attempt > 1 ? `#${s.attempt}` : ''} ${fmtSec(s.duration_sec)}`)
                        .join(' / ')
                    : undefined
                }
              >
                {t.pipeline
                  ? `${stageLabel(t.stage)}${t.stage_retries ? ` · 回炉${t.stage_retries}` : ''}`
                  : '-'}
              </td>
              <td>{t.duration_sec != null ? fmtSec(t.duration_sec) : '-'}</td>
              <td>{t.component}</td>
              <td className="mono">{t.branch}</td>
              <td className="mono">{t.client || '-'}</td>
              <td className="mono">{t.session || '-'}</td>
              <td>{t.event_count}</td>
              <td>{t.watchers}</td>
              <td className="mono">
                {t.run ? (
                  <>
                    {t.run.pid || 'spawning'} · {fmtSec(Math.max(0, (nowTs - Date.parse(t.run.started_at)) / 1000))}
                  </>
                ) : (
                  '-'
                )}
              </td>
              <td>{t.last_event_at ? fmtTime(t.last_event_at) : t.last_message_at ? fmtTime(t.last_message_at) : '-'}</td>
              <td>
                {t.run && !t.run.stopping && (
                  <button
                    className="adm-stop"
                    onClick={(e) => {
                      e.stopPropagation()
                      stop(t.id)
                    }}
                  >
                    停止
                  </button>
                )}
              </td>
              <td>
                <button
                  className="adm-link"
                  onClick={(e) => {
                    e.stopPropagation()
                    setLogTask(logTask?.id === t.id ? null : t)
                  }}
                >
                  {logTask?.id === t.id ? '收起' : '查看'}
                </button>
              </td>
            </tr>
          ))}
          {data.tasks.length === 0 && (
            <tr>
              <td colSpan={13} className="adm-none">
                暂无任务
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {logTask && (
        <div className="adm-log">
          <div className="adm-log-head">
            <span>
              运行日志 · {logTask.component} · <span className="mono">{logTask.id}</span> · {logTask.branch}
            </span>
            <button className="adm-link" onClick={() => setLogTask(null)}>
              关闭
            </button>
          </div>
          <LogPanel events={logEvents} />
        </div>
      )}
      <p className="admin-hint">点击任意任务行查看其最近一次运行日志（进行中实时追加，已结束为最后一次 run 留存的最近 400 条）。</p>
    </div>
  )
}
