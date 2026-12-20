import { useState } from 'react'
import type { Track } from '../api/client'

interface Props {
  track: Track
  categories: string[]
  vocab: Record<string, { tag: string; count: number }[]>
  onAdd: (category: string, tag: string) => void
  onRemove: (category: string, tag: string) => void
}

/** One row per My Tag category: current chips + an input that suggests tags already in use. */
export function TagEditor({ track, categories, vocab, onAdd, onRemove }: Props) {
  const [newCat, setNewCat] = useState('')
  const [extra, setExtra] = useState<string[]>([])
  const cats = [...new Set([...categories, ...track.tags.map((t) => t.category), ...extra])]

  return (
    <div className="tag-editor">
      <div className="section-title">My Tags</div>
      {cats.map((cat) => (
        <TagRow
          key={cat}
          category={cat}
          tags={track.tags.filter((t) => t.category === cat).map((t) => t.tag)}
          suggestions={(vocab[cat] ?? []).map((v) => v.tag)}
          onAdd={(t) => onAdd(cat, t)}
          onRemove={(t) => onRemove(cat, t)}
        />
      ))}
      <form
        className="new-cat"
        onSubmit={(e) => {
          e.preventDefault()
          const c = newCat.trim()
          if (c && !cats.includes(c)) setExtra([...extra, c])
          setNewCat('')
        }}
      >
        <input placeholder="+ new category" value={newCat} onChange={(e) => setNewCat(e.target.value)} />
      </form>
    </div>
  )
}

function TagRow(props: {
  category: string
  tags: string[]
  suggestions: string[]
  onAdd: (t: string) => void
  onRemove: (t: string) => void
}) {
  const [v, setV] = useState('')
  const listId = `sugg-${props.category.replace(/\W/g, '_')}`
  const unused = props.suggestions.filter((s) => !props.tags.includes(s))
  return (
    <div className="tag-row">
      <div className="tag-cat">{props.category}</div>
      <div className="tag-chips">
        {props.tags.map((t) => (
          <span key={t} className="chip">
            {t}
            <button onClick={() => props.onRemove(t)} aria-label={`remove ${t}`}>
              ×
            </button>
          </span>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (v.trim()) props.onAdd(v.trim())
            setV('')
          }}
        >
          <input
            className="chip-input"
            list={listId}
            placeholder="add…"
            value={v}
            onChange={(e) => setV(e.target.value)}
          />
          <datalist id={listId}>
            {unused.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </form>
      </div>
      {unused.length > 0 && (
        <div className="quick-tags">
          {unused.slice(0, 6).map((s) => (
            <button key={s} className="chip ghost" onClick={() => props.onAdd(s)}>
              + {s}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
