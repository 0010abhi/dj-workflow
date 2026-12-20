import type { Track } from '../api/client'
import { camelot, displayTitle, duration } from '../lib/format'
import { EnergyBar, GradeBadge } from './QualityPanel'

export interface Group {
  key: string
  title: string
  members: Track[]
  keeperId: number | null
}

interface Props {
  mode: 'duplicates' | 'variants'
  groups: Group[]
  playingId: number | null
  selectedId: number | null
  onPlay: (t: Track) => void
  onSelect: (t: Track) => void
  onKeep: (t: Track) => void
}

/** Review screen: each card is one song. Duplicates: the kept copy (shown in All Tracks) and
 *  the copies hidden behind it. Variants: every version you have of the song. */
export function GroupList(p: Props) {
  if (!p.groups.length)
    return <div className="empty">{p.mode === 'duplicates' ? 'No duplicates.' : 'No songs with several versions.'}</div>
  return (
    <div className="groups">
      <p className="hint group-hint">
        {p.mode === 'duplicates'
          ? 'Same song, same version, same length. The top row is the copy kept in All Tracks, picked by measured quality. Play them and press "Keep this one" if your ears disagree. Nothing is deleted.'
          : 'Different versions of the same song (extended, radio, remixes, edits). They all stay in All Tracks; pick the one that fits the set.'}
      </p>
      {p.groups.map((g) => (
        <section key={g.key} className="group-card">
          <header>
            <span className="group-title">{g.title}</span>
            <span className="muted small">
              {g.members.length} {p.mode === 'duplicates' ? 'copies' : 'versions'}
            </span>
          </header>
          {g.members.map((t) => {
            const kept = t.id === g.keeperId
            const q = t.quality
            const m = (q?.measurements ?? {}) as Record<string, number | string | null>
            const fmt = [
              m.codec ? String(m.codec).toUpperCase() : t.codec?.toUpperCase(),
              (m.bitrate ?? t.bitrate) ? `${Math.round(Number(m.bitrate ?? t.bitrate))}k` : null,
              m.spectral_ceiling_hz ? `${(Number(m.spectral_ceiling_hz) / 1000).toFixed(1)} kHz` : null,
              m.lufs_integrated != null ? `${Number(m.lufs_integrated).toFixed(1)} LUFS` : null,
            ]
              .filter(Boolean)
              .join(' · ')
            const origin = t.origins.find((o) => o.status === 'copied') ?? t.origins[0]
            return (
              <div
                key={t.id}
                className={`group-row ${kept ? 'kept' : ''} ${p.selectedId === t.id ? 'selected' : ''}`}
                onClick={() => p.onSelect(t)}
              >
                <button
                  className={`row-play ${p.playingId === t.id ? 'on' : ''}`}
                  onClick={(e) => {
                    e.stopPropagation()
                    p.onPlay(t)
                  }}
                  aria-label="Play"
                >
                  {p.playingId === t.id ? '▶' : '▷'}
                </button>
                <GradeBadge grade={q?.club} />
                <div className="group-main">
                  <div className="group-name">
                    {p.mode === 'variants' ? t.versions?.label || 'Original / unlabelled' : displayTitle(t)}
                    {t.preferred && <span className="pill user">your pick</span>}
                  </div>
                  <div className="muted small">
                    {p.mode === 'variants' && `${t.artist ?? ''} · `}
                    {fmt || 'not analysed yet'}
                  </div>
                </div>
                <span className="num muted">{duration(t.duration)}</span>
                <span className="group-key">{camelot(t)}</span>
                <EnergyBar energy={t.mik?.energy} />
                <span className="muted small group-from" title={origin?.path}>
                  {origin?.folder}
                </span>
                {p.mode === 'duplicates' &&
                  (kept ? (
                    <span className="pill copied">kept</span>
                  ) : (
                    <button
                      className="keep-btn"
                      onClick={(e) => {
                        e.stopPropagation()
                        p.onKeep(t)
                      }}
                    >
                      Keep this one
                    </button>
                  ))}
              </div>
            )
          })}
        </section>
      ))}
    </div>
  )
}
