import { useEffect, useRef, useState } from 'react'
import type { Track } from '../api/client'
import { COLOR_HEX, GRADE_LABEL, camelot, displayTitle, duration, sourceLabel } from '../lib/format'
import { EnergyBar, GradeBadge } from './QualityPanel'
import { Stars } from './Stars'
import { SURE, crateLabel, crateSegments, crateShort } from '../lib/crates'

export type SortKey = 'title' | 'artist' | 'crate' | 'genre' | 'bpm' | 'musical_key' | 'energy' | 'club' | 'year' | 'duration' | 'rating' | 'added_at' | 'source'

interface Column {
  key: SortKey | 'tags' | 'color'
  label: string
  width: string
  align?: 'right'
}

const COLUMNS: Column[] = [
  { key: 'color', label: '', width: '6px' },
  { key: 'title', label: 'Title', width: 'minmax(180px, 2.2fr)' },
  { key: 'artist', label: 'Artist', width: 'minmax(120px, 1.4fr)' },
  { key: 'crate', label: 'Crate', width: 'minmax(100px, 1fr)' },
  { key: 'genre', label: 'Genre', width: 'minmax(80px, 0.8fr)' },
  { key: 'bpm', label: 'BPM', width: '58px', align: 'right' },
  { key: 'musical_key', label: 'Key', width: '44px' },
  { key: 'energy', label: 'Energy', width: '64px' },
  { key: 'club', label: 'Club', width: '44px' },
  { key: 'year', label: 'Year', width: '54px', align: 'right' },
  { key: 'duration', label: 'Time', width: '54px', align: 'right' },
  { key: 'rating', label: 'Rating', width: '84px' },
  { key: 'tags', label: 'My Tags', width: 'minmax(100px, 1.2fr)' },
  { key: 'source', label: 'From', width: 'minmax(110px, 1.1fr)' },
]

const ROW_H = 34
const OVERSCAN = 12

interface Props {
  tracks: Track[]
  selected: Set<number>
  focusId: number | null
  playingId: number | null
  sort: { key: SortKey; dir: 1 | -1 }
  onSort: (key: SortKey) => void
  onSelect: (ids: Set<number>, focusId: number) => void
  onPlay: (t: Track) => void
  onRate: (t: Track, rating: number) => void
  mik: boolean
}

export function TrackTable(p: Props) {
  const cols = p.mik ? COLUMNS : COLUMNS.filter((c) => c.key !== 'energy')
  const GRID = cols.map((c) => c.width).join(' ')
  const scroller = useRef<HTMLDivElement>(null)
  const [scrollTop, setScrollTop] = useState(0)
  const [height, setHeight] = useState(800)
  const anchor = useRef<number | null>(null)

  useEffect(() => {
    const el = scroller.current
    if (!el) return
    const ro = new ResizeObserver(() => setHeight(el.clientHeight))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Keep the focused row visible when it moves via the keyboard.
  useEffect(() => {
    const el = scroller.current
    if (!el || p.focusId == null) return
    const i = p.tracks.findIndex((t) => t.id === p.focusId)
    if (i < 0) return
    const top = i * ROW_H
    if (top < el.scrollTop) el.scrollTop = top
    else if (top + ROW_H > el.scrollTop + el.clientHeight) el.scrollTop = top + ROW_H - el.clientHeight
  }, [p.focusId, p.tracks])

  const first = Math.max(0, Math.floor(scrollTop / ROW_H) - OVERSCAN)
  const last = Math.min(p.tracks.length, Math.ceil((scrollTop + height) / ROW_H) + OVERSCAN)

  function click(e: React.MouseEvent, index: number, t: Track) {
    let next: Set<number>
    if (e.shiftKey && anchor.current != null) {
      const [a, b] = [anchor.current, index].sort((x, y) => x - y)
      next = new Set(p.tracks.slice(a, b + 1).map((x) => x.id))
    } else if (e.metaKey || e.ctrlKey) {
      next = new Set(p.selected)
      if (next.has(t.id)) next.delete(t.id)
      else next.add(t.id)
      anchor.current = index
    } else {
      next = new Set([t.id])
      anchor.current = index
    }
    p.onSelect(next, t.id)
  }

  return (
    <div className="table">
      <div className="thead" style={{ gridTemplateColumns: GRID }}>
        {cols.map((c) => {
          const sortable = c.key !== 'tags' && c.key !== 'color'
          const active = p.sort.key === c.key
          return (
            <div
              key={c.key}
              className={`th ${sortable ? 'sortable' : ''} ${active ? 'sorted' : ''} ${c.align ?? ''}`}
              onClick={() => sortable && p.onSort(c.key as SortKey)}
            >
              {c.label}
              {active && <span className="sort-arrow">{p.sort.dir === 1 ? '▲' : '▼'}</span>}
            </div>
          )
        })}
      </div>
      <div
        className="tbody"
        ref={scroller}
        onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
      >
        {p.tracks.length === 0 && <div className="empty">No tracks match.</div>}
        <div style={{ height: p.tracks.length * ROW_H, position: 'relative' }}>
          {p.tracks.slice(first, last).map((t, i) => {
            const index = first + i
            const cls = [
              'tr',
              index % 2 ? 'odd' : '',
              p.selected.has(t.id) ? 'selected' : '',
              p.playingId === t.id ? 'playing' : '',
            ].join(' ')
            return (
              <div
                key={t.id}
                className={cls}
                style={{ top: index * ROW_H, height: ROW_H, gridTemplateColumns: GRID }}
                onClick={(e) => click(e, index, t)}
                onDoubleClick={() => p.onPlay(t)}
              >
                <div className="td color-cell">
                  {t.color && <span style={{ background: COLOR_HEX[t.color] }} />}
                </div>
                <div className="td title-cell" title={t.filename}>
                  {p.playingId === t.id && <span className="eq">▶</span>}
                  {displayTitle(t)}
                  {t.meta_source === 'filename' && (
                    <span className="badge" title="No tags in the file: parsed from the filename">
                      name
                    </span>
                  )}
                </div>
                <div className="td muted">{t.artist}</div>
                <div
                  className={`td crate-cell ${t.crate?.family ?? 'unsorted'} ${t.crate && t.crate.source === 'auto' && t.crate.confidence < SURE ? 'guess' : ''}`}
                  title={t.crate ? `${crateLabel(crateSegments(t.crate).join('/'))}\n${t.crate.reasons.join('\n')}` : 'Not sorted yet: run djpipe crates'}
                >
                  {crateShort(t.crate)}
                  {t.crate?.source === 'user' && <span className="crate-mine" title="Set by you">✓</span>}
                </div>
                <div className="td muted">{t.genre}</div>
                <div className="td num" title={t.grid ? `Beatgrid: ${t.grid.verdict ?? 'not checked'}${t.grid.edited ? ' (edited by you)' : ''}` : undefined}>
                  {t.grid?.verdict === 'off_grid' && <span className="grid-warn">≈</span>}
                  {t.grid?.edited && <span className="grid-edited">✎</span>}
                  {t.bpm ? t.bpm.toFixed(t.bpm % 1 ? 1 : 0) : ''}
                </div>
                <div className="td">{camelot(t)}</div>
                {p.mik && (
                  <div className="td">
                    <EnergyBar energy={t.mik?.energy} />
                  </div>
                )}
                <div className="td">
                  <GradeBadge
                    grade={t.quality?.club}
                    title={
                      t.quality?.club
                        ? `Club ${t.quality.club} (${GRADE_LABEL[t.quality.club]}) · Sets ${t.quality.set}` +
                          (t.quality.issues[0] ? `\n${t.quality.issues[0].message}` : '')
                        : undefined
                    }
                  />
                </div>
                <div className="td num muted">{t.year}</div>
                <div className="td num muted">{duration(t.duration)}</div>
                <div className="td" onClick={(e) => e.stopPropagation()}>
                  <Stars value={t.rating} small onChange={(r) => p.onRate(t, r)} />
                </div>
                <div className="td tags-cell">
                  {t.tags.map((g) => (
                    <span key={g.category + g.tag} className="chip tiny" title={g.category}>
                      {g.tag}
                    </span>
                  ))}
                </div>
                <div className="td muted small" title={t.origins.map((o) => o.folder).join('\n')}>
                  {sourceLabel(t)}
                  {t.origins.length > 1 && <span className="dup">×{t.origins.length}</span>}
                </div>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
