import { useEffect, useState } from 'react'
import { api } from '../api.js'
import BranchSelect from './BranchSelect.jsx'

export default function SetupWizard() {
  const [repo, setRepo] = useState('')
  const [useWorktree, setUseWorktree] = useState(true)
  const [wtDir, setWtDir] = useState('')
  const [base, setBase] = useState('feature/ui')
  const [bases, setBases] = useState([])
  const [branchesLoading, setBranchesLoading] = useState(false)
  const [branchesErr, setBranchesErr] = useState('')
  const [model, setModel] = useState('')
  const [models, setModels] = useState([])
  const [qoder, setQoder] = useState(null)
  const [pass, setPass] = useState('')
  const [passSet, setPassSet] = useState(false)
  const [libPkg, setLibPkg] = useState('')
  const [iconsPkg, setIconsPkg] = useState('')
  const [docsPort, setDocsPort] = useState('')
  const [err, setErr] = useState('')
  const [saving, setSaving] = useState(false)

  async function checkQoder(force = false) {
    try {
      const d = await api(`/api/setup/check${force ? '?force=1' : ''}`)
      setQoder(d)
      setModels(d.models || [])
      setModel((cur) => {
        if (cur) return cur
        const list = d.models || []
        return list.includes('Kimi-K3.2-Flash') ? 'Kimi-K3.2-Flash' : list[0] || ''
      })
      if (d.logged_in === null && d.installed) {
        setTimeout(() => checkQoder(false), 2000)
      }
    } catch {
      setQoder({ installed: false, logged_in: false, models: [], ego_installed: null })
    }
  }

  async function loadBranches(repoPath, preferred) {
    setBranchesLoading(true)
    setBranchesErr('')
    try {
      const d = await api(`/api/setup/branches?repo=${encodeURIComponent(repoPath)}`)
      setBases(d.branches || [])
      setBase((cur) => {
        if (preferred) return preferred
        if (cur && (d.branches || []).includes(cur)) return cur
        return d.default || cur
      })
    } catch (e) {
      setBranchesErr(e.message)
      setBases([])
    } finally {
      setBranchesLoading(false)
    }
  }

  useEffect(() => {
    api('/api/setup/status')
      .then((d) => {
        setRepo(d.default_repo || '')
        setUseWorktree(d.use_worktree !== false)
        setWtDir(d.worktrees_dir || '')
        setBase(d.base_branch || 'feature/ui')
        setModel(d.qoder_model || '')
        setPassSet(!!d.ssh_passphrase_set)
        setLibPkg(d.library_package || '')
        setIconsPkg(d.icons_package || '')
        setDocsPort(String(d.docs_port || ''))
        if (d.default_repo && d.repo_ok) loadBranches(d.default_repo, d.base_branch)
      })
      .catch((e) => setErr(e.message))
    checkQoder()
  }, [])

  async function save() {
    if (saving) return
    setErr('')
    setSaving(true)
    try {
      await api('/api/setup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          default_repo: repo,
          use_worktree: useWorktree,
          worktrees_dir: wtDir,
          base_branch: base,
          qoder_model: model,
          ssh_passphrase: pass,
          library_package: libPkg,
          icons_package: iconsPkg,
          docs_port: Number(docsPort) || 0,
        }),
      })
      location.reload()
    } catch (e) {
      setErr(e.message)
      setSaving(false)
    }
  }

  return (
    <div className="setup-page">
      <div className="setup-card">
        <h1>首次使用 · 初始化配置</h1>
        <p className="setup-sub">完成以下配置后即可开始使用，配置保存到本机 data/config.json（不会进 git）。</p>

        <div className="setup-step">
          <div className="setup-step-title">1. 运行环境</div>
          {qoder === null ? (
            <div className="setup-note">检测中…</div>
          ) : qoder.logged_in === null ? (
            <div className="setup-note">qoder CLI 登录状态检测中…（首次探测可能要十几秒）</div>
          ) : !qoder.installed ? (
            <div className="setup-note bad">
              未检测到 qoder CLI。请在终端安装并登录：
              <code>curl -fsSL https://qoder.com/install | bash</code>
              <code>qoder login</code>
            </div>
          ) : !qoder.logged_in ? (
            <div className="setup-note warn">
              qoder CLI 已安装但未登录，请在终端执行 <code>qoder login</code> 完成授权后点「重新检测」。
            </div>
          ) : (
            <div className="setup-note ok">qoder CLI 已安装并已登录</div>
          )}
          {qoder?.ego_installed === false ? (
            <div className="setup-note warn">
              <span>
                未检测到 ego lite（<code>ego-browser</code>），组件验收的浏览器截图比对必需。安装：在 Qoder 安装 ego-browser 技能后执行
              </span>
              <code>sh ~/.agents/skills/ego-browser/scripts/install.sh</code>
              <span>完成 ego lite 应用首次引导后，确保 <code>ego-browser</code> 在 PATH。</span>
            </div>
          ) : qoder?.ego_installed ? (
            <div className="setup-note ok">ego lite（ego-browser）已安装</div>
          ) : null}
          <button type="button" className="setup-link" onClick={() => checkQoder(true)}>
            重新检测
          </button>
        </div>

        <div className="setup-step">
          <div className="setup-step-title">2. 组件库与分支</div>
          <label className="setup-field">
            <span>组件库本地仓库路径（@seakoi/design 本地 clone）</span>
            <div className="setup-inline">
              <input
                value={repo}
                placeholder="~/Desktop/Project/design"
                onChange={(e) => setRepo(e.target.value)}
                onBlur={() => repo && loadBranches(repo)}
              />
              <button type="button" className="setup-link" onClick={() => repo && loadBranches(repo)}>
                校验 / 加载分支
              </button>
            </div>
          </label>
          {branchesErr && <pre className="err">{branchesErr}</pre>}
          <label className="setup-field">
            <span>基线分支（远端 origin）</span>
            <BranchSelect value={base} options={bases} loading={branchesLoading} onChange={setBase} />
          </label>
          <label className="setup-check">
            <input type="checkbox" checked={useWorktree} onChange={(e) => setUseWorktree(e.target.checked)} />
            为每个任务创建独立 git worktree（推荐）
          </label>
          {useWorktree && (
            <label className="setup-field">
              <span>worktree 目录</span>
              <input value={wtDir} placeholder="默认与仓库同级的 design-worktrees" onChange={(e) => setWtDir(e.target.value)} />
            </label>
          )}
        </div>

        <div className="setup-step">
          <div className="setup-step-title">3. 模型与其它</div>
          <label className="setup-field">
            <span>qoder 模型</span>
            {models.length > 0 ? (
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                {!models.includes(model) && model && <option value={model}>{model}</option>}
                {models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            ) : (
              <input value={model} placeholder="Kimi-K3.2-Flash" onChange={(e) => setModel(e.target.value)} />
            )}
          </label>
          <label className="setup-field">
            <span>Git SSH 私钥口令（可选{passSet ? '，已设置；留空保留' : ''}）</span>
            <input type="password" value={pass} onChange={(e) => setPass(e.target.value)} />
          </label>
          <details className="setup-more">
            <summary>更多设置（组件库包名 / 图标包 / 文档端口）</summary>
            <label className="setup-field">
              <span>组件库包名</span>
              <input value={libPkg} onChange={(e) => setLibPkg(e.target.value)} />
            </label>
            <label className="setup-field">
              <span>图标包名</span>
              <input value={iconsPkg} onChange={(e) => setIconsPkg(e.target.value)} />
            </label>
            <label className="setup-field">
              <span>文档站端口</span>
              <input value={docsPort} onChange={(e) => setDocsPort(e.target.value)} />
            </label>
          </details>
        </div>

        {err && <pre className="err">{err}</pre>}
        <button className="setup-save" onClick={save} disabled={saving || !repo}>
          {saving ? '保存中…' : '保存并开始'}
        </button>
      </div>
    </div>
  )
}
