import { useEffect, useState } from 'react'
import { api, type ActivityEvent, type Track, type TrackPatch } from '../api/client'
import { COLOR_HEX, displayTitle, duration, hue, initials } from '../lib/format'
import { Stars } from './Stars'
import { GradeBadge, QualityPanel } from './QualityPanel'
import { TagEditor } from './TagEditor'
import { CratePicker } from './CratePicker'
import { Timeline } from './Timeline'

interface Props {
  track: Track
  colors: string[]
  categories: string[]
  vocab: Record<string, { tag: string; count: number }[]>
  onChanged: (t: Track) => void
  onError: (msg: string) => void
  onPlay: (t: Track) => void
  related: (ids: number[]) => Track[]
  onOpen: (t: Track) => void
  onKeep: (t: Track) => void
  onEdit: (t: Track) => void
  onOpenKb: (slug: string) => void
  why: Record<string, string>
  mik: boolean
}

export function DetailPanel(props: Props) {
  const { track, colors, categories, vocab, onChanged, onError, onPlay } = props
  const [events, setEvents] = useState<ActivityEvent[]>([])
  const [tab, setTab] = useState<'tags' | 'quality' | 'versions' | 'origin' | 'activity'>('tags')
  const v = track.versions
  const nVersions = (v?.duplicates.length ?? 0) + (v?.variants.length ?? 0)

  // Re-fetch the trail whenever the track (or anything on it) changes.
  useEffect(() => {
    let live = true
    api.trackEvents(track.id).then((e) => live && setEvents(e), (e) => onError(String(e)))
    return () => {
      live = false
    }
  }, [track.id, track.updated_at, track.tags.length, onError])

  async function run(p: Promise<Track>) {
    try {
      onChanged(await p)
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e))
    }
  }
  const patch = (body: TrackPatch) => run(api.patch(track.id, body))

  const h = hue(track.artist || track.filename)
  return (
    <aside className="detail">
      <div className="detail-head">
        <button
          className="cover"
          style={{ background: `linear-gradient(135deg, hsl(${h} 70% 45%), hsl(${(h + 60) % 360} 70% 25%))` }}
          onClick={() => onPlay(track)}
          title="Play"
        >
          <span>{initials(track)}</span>
          <span className="cover-play">▶</span>
        </button>
        <div className="detail-titles">
          <h2 title={displayTitle(track)}>{displayTitle(track)}</h2>
          <div className="muted">{track.artist || 'Unknown artist'}</div>
          <div className="meta-line">
            {[
              duration(track.duration),
              track.codec?.toUpperCase(),
              track.bitrate ? `${Math.round(track.bitrate)} kbps` : null,
            ]
              .filter(Boolean)
              .join('  ·  ')}
          </div>
        </div>
      </div>

      <button className="edit-grid-btn" onClick={() => props.onEdit(track)}>
        📏 Beatgrid &amp; fix
        {track.grid?.verdict && <span className={`verdict-dot v-${track.grid.verdict}`} />}
        <span className="muted small">
          {track.grid?.verdict === 'off_grid'
            ? 'off grid'
            : track.grid?.verdict
              ? track.grid.verdict
              : 'check grid, loudness'}
        </span>
      </button>

      <CratePicker track={track} onChanged={onChanged} onError={onError} />

      <div className="detail-quick">
        <Stars value={track.rating} onChange={(rating) => patch({ rating })} />
        <div className="color-row">
          {colors.map((c) => (
            <button
              key={c}
              title={c}
              className={`color-dot sm ${track.color === c ? 'active' : ''}`}
              style={{ background: COLOR_HEX[c] }}
              onClick={() => patch({ color: (track.color === c ? null : c) as TrackPatch['color'] })}
            />
          ))}
        </div>
      </div>

      <div className="tabs">
        {(['tags', 'quality', 'versions', 'origin', 'activity'] as const).map((t) => (
          <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
            {t === 'tags' ? (
              'Tags & Info'
            ) : t === 'quality' ? (
              <>
                Quality <GradeBadge grade={track.quality?.club} />
              </>
            ) : t === 'versions' ? (
              `Versions (${nVersions})`
            ) : t === 'origin' ? (
              `Origin (${track.origins.length})`
            ) : (
              `Activity (${events.length})`
            )}
          </button>
        ))}
      </div>

      <div className="detail-body">
        {tab === 'tags' && (
          <>
            <TagEditor
              track={track}
              categories={categories}
              vocab={vocab}
              onAdd={(c, t) => run(api.addTag(track.id, c, t))}
              onRemove={(c, t) => run(api.removeTag(track.id, c, t))}
            />
            <div className="fields">
              <Field label="Title" value={track.title} onSave={(v) => patch({ title: v })} />
              <Field label="Artist" value={track.artist} onSave={(v) => patch({ artist: v })} />
              <Field label="Genre" value={track.genre} onSave={(v) => patch({ genre: v })} />
              <div className="field-row">
                <Field label="BPM" value={track.bpm} numeric onSave={(v) => patch({ bpm: v == null ? null : Number(v) })} />
                <Field label="Key" value={track.musical_key} onSave={(v) => patch({ musical_key: v })} />
                <Field label="Year" value={track.year} numeric onSave={(v) => patch({ year: v == null ? null : Number(v) })} />
              </div>
              <Field label="Album" value={track.album} onSave={(v) => patch({ album: v })} />
              <Field label="Comment" value={track.comment} multiline onSave={(v) => patch({ comment: v })} />
            </div>
            <p className="hint">
              Rating, color, comment, genre and My Tags map onto Rekordbox fields for the export
              step. Edits are saved in the library (not written into the file yet).
            </p>
          </>
        )}

        {tab === 'quality' && <QualityPanel track={track} mik={props.mik} why={props.why} onOpenKb={props.onOpenKb} />}

        {tab === 'versions' && (
          <div className="versions">
            {v?.duplicate_of != null && (
              <p className="hint">
                This copy is hidden from All Tracks: another copy of the same version was kept.
              </p>
            )}
            <div className="section-title">Duplicates (same version)</div>
            {v?.duplicates.length ? (
              props.related([track.id, ...v.duplicates]).map((t) => (
                <RelatedRow
                  key={t.id}
                  t={t}
                  current={t.id === track.id}
                  kept={t.versions?.duplicate_of == null}
                  onOpen={props.onOpen}
                  onPlay={onPlay}
                  onKeep={props.onKeep}
                />
              ))
            ) : (
              <p className="hint">No other copies.</p>
            )}
            <div className="section-title">Variants (other versions of the song)</div>
            {v?.variants.length ? (
              props.related(v.variants).map((t) => (
                <RelatedRow key={t.id} t={t} variant onOpen={props.onOpen} onPlay={onPlay} />
              ))
            ) : (
              <p className="hint">No other versions found.</p>
            )}
          </div>
        )}

        {tab === 'origin' && (
          <div className="origins">
            <div className="origin-inbox">
              <div className="label">In the inbox</div>
              <code>{track.path}</code>
            </div>
            {track.origins.map((o) => (
              <div key={o.path} className={`origin ${o.status}`}>
                <span className={`pill ${o.status}`}>{o.status === 'copied' ? 'copied from' : 'identical copy'}</span>
                <div className="origin-folder">{o.folder}</div>
                <code>{o.path}</code>
              </div>
            ))}
          </div>
        )}

        {tab === 'activity' && <Timeline events={events} />}
      </div>
    </aside>
  )
}

function Field(props: {
  label: string
  value: string | number | null | undefined
  numeric?: boolean
  multiline?: boolean
  onSave: (v: string | null) => void
}) {
  const initial = props.value == null ? '' : String(props.value)
  const [v, setV] = useState(initial)
  useEffect(() => setV(initial), [initial])
  const commit = () => {
    const next = v.trim()
    if (next === initial) return
    if (props.numeric && next && isNaN(Number(next))) {
      setV(initial)
      return
    }
    props.onSave(next === '' ? null : next)
  }
  const common = {
    value: v,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setV(e.target.value),
    onBlur: commit,
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' && !(props.multiline && e.shiftKey)) {
        e.preventDefault()
        ;(e.target as HTMLElement).blur()
      }
      if (e.key === 'Escape') {
        setV(initial)
        ;(e.target as HTMLElement).blur()
      }
    },
  }
  return (
    <label className="field">
      <span>{props.label}</span>
      {props.multiline ? <textarea rows={2} {...common} /> : <input inputMode={props.numeric ? 'decimal' : undefined} {...common} />}
    </label>
  )
}

function RelatedRow(props: {
  t: Track
  current?: boolean
  kept?: boolean
  variant?: boolean
  onOpen: (t: Track) => void
  onPlay: (t: Track) => void
  onKeep?: (t: Track) => void
}) {
  const { t } = props
  const m = (t.quality?.measurements ?? {}) as Record<string, number | string | null>
  return (
    <div className={`related ${props.current ? 'current' : ''}`} onClick={() => props.onOpen(t)}>
      <button
        className="row-play"
        onClick={(e) => {
          e.stopPropagation()
          props.onPlay(t)
        }}
        aria-label="Play"
      >
        ▷
      </button>
      <GradeBadge grade={t.quality?.club} />
      <div className="related-main">
        <div>{props.variant ? t.versions?.label || 'Original / unlabelled' : (t.origins[0]?.folder ?? t.filename)}</div>
        <div className="muted small">
          {[
            duration(t.duration),
            m.codec ? String(m.codec).toUpperCase() : t.codec?.toUpperCase(),
            (m.bitrate ?? t.bitrate) ? `${Math.round(Number(m.bitrate ?? t.bitrate))}k` : null,
            m.spectral_ceiling_hz ? `${(Number(m.spectral_ceiling_hz) / 1000).toFixed(1)} kHz` : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </div>
      </div>
      {!props.variant &&
        (props.kept ? (
          <span className="pill copied">kept</span>
        ) : (
          props.onKeep && (
            <button
              className="keep-btn"
              onClick={(e) => {
                e.stopPropagation()
                props.onKeep?.(t)
              }}
            >
              Keep
            </button>
          )
        ))}
    </div>
  )
}
