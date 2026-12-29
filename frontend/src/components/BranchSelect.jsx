import { useEffect, useMemo, useRef, useState } from 'react'

export default function BranchSelect({ value, options, onChange, loading = false }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState(value || '')
  const [hi, setHi] = useState(0)
  const boxRef = useRef(null)

  useEffect(() => {
    setQuery(value || '')
  }, [value])

  useEffect(() => {
    function onDoc(e) {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = q && query !== value ? options.filter((o) => o.toLowerCase().includes(q)) : options
    return list.slice(0, 100)
  }, [query, options, value])

  function pick(b) {
    onChange(b)
    setQuery(b)
    setOpen(false)
    setHi(0)
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setOpen(true)
      setHi((h) => Math.min(h + 1, Math.max(filtered.length - 1, 0)))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setHi((h) => Math.max(h - 1, 0))
    } else if (e.key === 'Enter') {
      if (open && filtered[hi]) {
        e.preventDefault()
        pick(filtered[hi])
      }
    } else if (e.key === 'Escape') {
      setOpen(false)
      setQuery(value || '')
    }
  }

  return (
    <div className="branch-combo" ref={boxRef}>
      <input
        aria-label="基线分支"
        value={loading ? '' : query}
        placeholder={loading ? '加载分支中…' : '基线分支（可搜索）'}
        disabled={loading}
        onChange={(e) => {
          setQuery(e.target.value)
          setOpen(true)
          setHi(0)
        }}
        onFocus={() => {
          if (loading) return
          setOpen(true)
          setHi(0)
        }}
        onBlur={() => {
          setOpen(false)
          setQuery(value || '')
        }}
        onKeyDown={onKeyDown}
      />
      {open && !loading && (
        <div className="branch-menu">
          {filtered.length === 0 && <div className="branch-none">无匹配分支</div>}
          {filtered.map((b, i) => (
            <button
              type="button"
              key={b}
              className={`branch-opt ${i === hi ? 'hi' : ''} ${b === value ? 'sel' : ''}`}
              onMouseEnter={() => setHi(i)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(b)}
            >
              {b}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
