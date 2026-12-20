import type { Track } from '../api/client'
import { GRADE_LABEL, camelot, mmss } from '../lib/format'

const SEVERITY_ICON = { bad: '✕', warn: '!', info: 'i' } as const

export function GradeBadge(props: { grade?: string | null; size?: 'sm' | 'lg'; title?: string }) {
  if (!props.grade) return <span className="grade none" title="Not analysed yet: run djpipe quality">–</span>
  return (
    <span className={`grade g${props.grade} ${props.size ?? 'sm'}`} title={props.title ?? GRADE_LABEL[props.grade]}>
      {props.grade}
    </span>
  )
}

export function EnergyBar(props: { energy?: number | null }) {
  if (!props.energy) return null
  return (
    <span className="energy" title={`Mixed In Key energy ${props.energy}/10`}>
      <span className="energy-fill" style={{ width: `${props.energy * 10}%` }} />
      <span className="energy-num">{props.energy}</span>
    </span>
  )
}

type Row = [label: string, value: string, hint?: string]

function measurementRows(m: Record<string, unknown>): Row[] {
  const n = (k: string) => (typeof m[k] === 'number' ? (m[k] as number) : null)
  const rows: Row[] = []
  const push = (label: string, v: number | null, fmt: (x: number) => string, hint?: string) => {
    if (v != null) rows.push([label, fmt(v), hint])
  }
  const codec = m.codec ? String(m.codec).toUpperCase() : null
  if (codec) rows.push(['Format', [codec, n('bitrate') ? `${Math.round(n('bitrate')!)} kbps` : null, n('sample_rate') ? `${(n('sample_rate')! / 1000).toFixed(1)} kHz` : null].filter(Boolean).join(' · ')])
  push('High end', n('spectral_ceiling_hz'), (x) => `${(x / 1000).toFixed(1)} kHz`, 'Where the audio really stops. 320/lossless ≈ 20 kHz, 128 kbps ≈ 16')
  push('Loudness', n('lufs_integrated'), (x) => `${x.toFixed(1)} LUFS`, 'Club tracks ≈ -10 to -6')
  push('True peak', n('true_peak_dbtp'), (x) => `${x >= 0 ? '+' : ''}${x.toFixed(1)} dBTP`)
  push('Dynamics', n('loudness_range_lu'), (x) => `${x.toFixed(1)} LU`, 'Loudness range: under 3 = squashed')
  push('Clipping', n('clip_ratio'), (x) => `${(x * 100).toFixed(3)} %`, 'Share of flattened samples')
  push('Bass phase', n('bass_correlation'), (x) => `${x >= 0 ? '+' : ''}${x.toFixed(2)}`, '+1 = solid mono bass, below 0 = cancels on mono club systems')
  push('Mono sum', n('mono_loss_db'), (x) => `${x.toFixed(1)} dB`, 'Level change when summed to mono')
  push('Sub-bass', n('sub_db'), (x) => `${x.toFixed(0)} dB`, '30-60 Hz vs 60-250 Hz')
  push('BPM (measured)', n('bpm'), (x) => x.toFixed(1))
  push('Silence at start', n('lead_silence_s'), (x) => `${x.toFixed(1)} s`)
  return rows
}

export function QualityPanel({
  track,
  mik = true,
  why = {},
  onOpenKb,
}: {
  track: Track
  mik?: boolean
  why?: Record<string, string>
  onOpenKb?: (slug: string) => void
}) {
  const q = track.quality
  const mikData = track.mik
  return (
    <div className="quality">
      {!q ? (
        <p className="hint">
          Not analysed yet. Run <code>djpipe quality</code> in the terminal; results appear here.
        </p>
      ) : q.error ? (
        <p className="hint">Analysis failed: {q.error}</p>
      ) : (
        <>
          <div className="grades">
            <div className="grade-card">
              <GradeBadge grade={q.club} size="lg" />
              <div>
                <div className="grade-title">Club</div>
                <div className="muted small">{GRADE_LABEL[q.club ?? '']}</div>
              </div>
            </div>
            <div className="grade-card">
              <GradeBadge grade={q.set} size="lg" />
              <div>
                <div className="grade-title">Sets</div>
                <div className="muted small">YouTube / Mixcloud</div>
              </div>
            </div>
          </div>

          {q.issues.length === 0 ? (
            <p className="ok-line">✓ No problems found.</p>
          ) : (
            <ul className="issues">
              {q.issues.map((i, k) => (
                <li key={k} className={`issue ${i.severity}`}>
                  <span className="issue-icon">{SEVERITY_ICON[i.severity]}</span>
                  <div>
                    <div>{i.message}</div>
                    {i.fix && <div className="issue-fix">→ {i.fix}</div>}
                    {why[i.code] && onOpenKb && (
                      <button className="linkish small" onClick={() => onOpenKb(why[i.code])}>
                        📖 Why does this matter?
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}

          <div className="section-title">Measurements</div>
          <table className="measures">
            <tbody>
              {measurementRows(q.measurements as Record<string, unknown>).map(([l, v, h]) => (
                <tr key={l} title={h}>
                  <td>{l}</td>
                  <td>{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">
            Not measurable yet, worth a listen: DJ-pool voice drops, vinyl crackle, and how long
            the intro/outro is.
          </p>
        </>
      )}

      {mik && <div className="section-title">Mixed In Key</div>}
      {!mik ? null : track.mik?.by_mik ? (
        <div className="mik">
          <div className="mik-row">
            <span className="mik-key">{camelot(track)}</span>
            <EnergyBar energy={mikData?.energy} />
          </div>
          {(mikData?.cues.length ?? 0) > 0 && (
            <div className="cues">
              {mikData!.cues.map((c, k) => (
                <span key={k} className="cue" title={c.name}>
                  {mmss(c.time_s)}
                </span>
              ))}
            </div>
          )}
        </div>
      ) : (
        <p className="hint">
          Not analysed by Mixed In Key yet. <code>djpipe mik analyse</code> hands missing tracks
          to MIK and reads the results back.
        </p>
      )}
    </div>
  )
}
