import { useState } from 'react'
import { api } from '../api.js'

export default function ConnectionTest() {
  const [state, setState] = useState(null)
  const [busy, setBusy] = useState(false)

  async function test() {
    setBusy(true)
    const t0 = performance.now()
    try {
      const d = await api('/api/health')
      setState({ ok: true, ms: Math.round(performance.now() - t0), ip: d.lan_ip })
    } catch (e) {
      setState({ ok: false, msg: e.message })
    } finally {
      setBusy(false)
    }
  }

  const port = location.port
  const lanUrl = state?.ip ? `http://${state.ip}:${port || 80}` : ''

  return (
    <div className="conn">
      <button className="conn-btn" onClick={test} disabled={busy}>
        {busy ? '测试中…' : '测试连接'}
      </button>
      {state?.ok && (
        <div className="conn-ok">
          后端正常 · {state.ms}ms
          <div className="conn-url">
            当前地址: {location.origin}
            {lanUrl && lanUrl !== location.origin && (
              <>
                <br />
                局域网地址: {lanUrl}
              </>
            )}
          </div>
        </div>
      )}
      {state && !state.ok && <div className="conn-err">连接失败：{state.msg}</div>}
    </div>
  )
}
