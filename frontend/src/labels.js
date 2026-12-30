export function statusLabel(s) {
  return (
    {
      running: '运行中',
      stopping: '停止中',
      idle: '空闲',
      error: '出错',
      stopped: '已停止',
    }[s] || s
  )
}

export function originLabel(s) {
  if (!s) return '-'
  if (s.startsWith('new branch from ')) return `从 ${s.slice('new branch from '.length)} 新建分支`
  if (s.startsWith('direct repo · ')) return `直接仓库 · ${originLabel(s.slice('direct repo · '.length))}`
  return (
    {
      'reused worktree': '复用已有 worktree',
      'existing local branch': '已有本地分支',
      'existing remote branch': '已有远端分支',
    }[s] || s
  )
}

export function stageLabel(s) {
  return (
    {
      implement: '实现中',
      verify: '验收中',
      done: '已完成',
      failed: '失败',
    }[s] || s || ''
  )
}
