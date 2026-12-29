function newId() {
  if (globalThis.crypto?.randomUUID) return crypto.randomUUID()
  const b = new Uint8Array(16)
  if (globalThis.crypto?.getRandomValues) crypto.getRandomValues(b)
  else for (let i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256)
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

export function clientId() {
  let id = localStorage.getItem('client_id')
  if (!id) {
    id = newId()
    localStorage.setItem('client_id', id)
  }
  return id
}

export async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}), 'X-Client-Id': clientId() }
  const res = await fetch(path, { ...opts, headers })
  if (!res.ok) {
    const text = await res.text()
    let msg = text || res.statusText
    try {
      const j = JSON.parse(text)
      if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* plain text error */
    }
    throw new Error(msg)
  }
  return res.json()
}
