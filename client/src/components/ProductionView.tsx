import { useEffect, useMemo, useState } from 'react'
import { productionApi, type ProductionItem } from '../api/client'
import { when } from '../lib/format'

const KIND: Record<ProductionItem['kind'], { label: string; icon: string; order: number }> = {
  logic_project: { label: 'Logic projects', icon: '◆', order: 0 },
  ableton_project: { label: 'Ableton projects', icon: '▦', order: 1 },
  ableton_library: { label: 'Ableton User Library', icon: '▤', order: 2 },
  samples: { label: 'Samples & audio', icon: '∿', order: 3 },
  notes: { label: 'Notes & plans', icon: '✎', order: 4 },
  archive: { label: 'Zip archives', icon: '⧈', order: 5 },
}

function size(b: number) {
  return b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`
}

/** 06_Production: projects to reopen, samples to preview, plans to reread. */
export function ProductionView(props: { query: string; onError: (m: string) => void }) {
  const [items, setItems] = useState<ProductionItem[] | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  const { onError } = props
  useEffect(() => {
    productionApi.items().then(setItems, (e) => onError(e.message))
  }, [onError])

  const groups = useMemo(() => {
    const q = props.query.trim().toLowerCase()
    const list = (items ?? []).filter((i) => !q || i.path.toLowerCase().includes(q))
    const by = new Map<ProductionItem['kind'], ProductionItem[]>()
    for (const i of list) by.set(i.kind, [...(by.get(i.kind) ?? []), i])
    return [...by.entries()].sort((a, b) => KIND[a[0]].order - KIND[b[0]].order)
  }, [items, props.query])

  if (!items) return <div className="empty">Loading…</div>
  if (!items.length)
    return (
      <div className="empty">
        Nothing here yet. Bring projects over with <code>djpipe production &lt;folder&gt; --apply</code>.
      </div>
    )
  return (
    <div className="groups">
      <p className="hint group-hint">
        Copied with folders intact into <code>~/Music/DJ_Pipeline/06_Production</code>, so projects
        open in Logic / Ableton from there. Click a samples folder to preview its sounds.
      </p>
      {playing && (
        <audio className="prod-audio" src={productionApi.audioUrl(playing)} controls autoPlay onEnded={() => setPlaying(null)} />
      )}
      {groups.map(([kind, list]) => (
        <section key={kind} className="group-card">
          <header>
            <span className="group-title">
              {KIND[kind].icon} {KIND[kind].label}
            </span>
            <span className="muted small">{list.length}</span>
          </header>
          {list.map((i) => (
            <div key={i.path}>
              <div
                className={`prod-row ${i.audio.length ? 'clickable' : ''}`}
                onClick={() => i.audio.length && setOpen(open === i.path ? null : i.path)}
              >
                <div className="group-main">
                  <div className="group-name">
                    {i.audio.length > 0 && <span className="muted">{open === i.path ? '▾' : '▸'}</span>}
                    {i.name}
                  </div>
                  <div className="muted small" title={i.path}>
                    {i.source} · {i.path.split('/').slice(1, -1).join(' / ') || '—'}
                  </div>
                </div>
                <span className="muted small">{i.files} files</span>
                <span className="muted small num">{size(i.size)}</span>
                <span className="muted small">{when(i.modified)}</span>
              </div>
              {open === i.path &&
                i.audio.map((a) => (
                  <div key={a} className={`prod-file ${playing === a ? 'on' : ''}`}>
                    <button className={`row-play ${playing === a ? 'on' : ''}`} onClick={() => setPlaying(playing === a ? null : a)}>
                      {playing === a ? '■' : '▷'}
                    </button>
                    <span>{a.split('/').pop()}</span>
                  </div>
                ))}
            </div>
          ))}
        </section>
      ))}
    </div>
  )
}
