import { useEffect, useRef, useState } from 'react'
import { fixApi, waitForJob, type FixIn, type Job, type Track } from '../api/client'

interface Props {
  track: Track
  gridDirty: boolean
  onDone: () => void
  onError: (m: string) => void
  onOpenKb: (slug: string) => void
}

const TARGETS = [-12, -10, -9, -8]

/** Corrections that write a new file: align bar 1 to the grid, loudness with a peak ceiling.
 *  Plan first (nothing happens), then preview A/B, then apply (original goes to the archive). */
export function FixPanel({ track, gridDirty, onDone, onError, onOpenKb }: Props) {
  const m = (track.quality?.measurements ?? {}) as Record<string, number | null>
  const hot = (m.true_peak_dbtp ?? -99) > -1
  const quiet = (m.lufs_integrated ?? 0) < -12
  const [align, setAlign] = useState<'pad' | 'trim' | null>(null)
  const [loud, setLoud] = useState(hot || quiet)
  const [target, setTarget] = useState(-9)
  const [plan, setPlan] = useState<Record<string, any> | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [preview, setPreview] = useState<Job | null>(null)
  const [which, setWhich] = useState<'original' | 'fixed'>('fixed')
  const [result, setResult] = useState<string | null>(null)
  const player = useRef<HTMLAudioElement | null>(null)

  const body: FixIn = {
    align,
    loudness: loud ? { target_lufs: target, ceiling_dbtp: -1, max_limit_db: 3 } : null,
  }
  const key = JSON.stringify(body)

  useEffect(() => {
    setPreview(null)
    if (!align && !loud) {
      setPlan(null)
      return
    }
    const t = setTimeout(() => {
      fixApi.plan(track.id, JSON.parse(key)).then(setPlan, (e) => onError(e.message))
    }, 200)
    return () => clearTimeout(t)
  }, [key, track.id, align, loud, onError])

  const run = async (kind: 'preview' | 'apply') => {
    setBusy(kind === 'preview' ? 'Rendering a 30 s before/after preview…' : 'Writing the corrected file, archiving the original, re-checking quality and grid…')
    setResult(null)
    try {
      const start = kind === 'preview' ? await fixApi.preview(track.id, body) : await fixApi.apply(track.id, body)
      const j = await waitForJob(start)
      if (j.status === 'error') throw new Error(j.error ?? 'failed')
      if (kind === 'preview') {
        setPreview(j)
        setWhich('fixed')
      } else {
        const r = j.result as any
        setResult(
          r?.changed
            ? `Saved ${r.new_path.split('/').pop()} (${r.lufs?.toFixed?.(1)} LUFS, peak ${r.peak_dbtp?.toFixed?.(1)} dBTP). The original is in Archive.`
            : r?.message ?? 'Nothing to change.',
        )
        setPreview(null)
        setAlign(null)
        onDone()
      }
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const switchTo = (w: 'original' | 'fixed') => {
    const a = player.current
    const t = a?.currentTime ?? 0
    const wasPlaying = a && !a.paused
    setWhich(w)
    requestAnimationFrame(() => {
      const b = player.current
      if (!b) return
      b.currentTime = t
      if (wasPlaying) b.play()
    })
  }

  const r = preview?.result as Record<string, any> | undefined
  const canAlign = !gridDirty
  return (
    <section className="fix">
      <div className="section-title">Fix and save a corrected file</div>
      <p className="hint">
        Nothing changes until you press <b>Apply</b>. The corrected file is a 24-bit AIFF (no extra quality loss); the
        original moves to the <b>Archive</b> with the reason, so you can restore it or delete it later.
      </p>
      <div className="fix-options">
        <label className={`fix-opt ${!canAlign ? 'disabled' : ''}`}>
          <input
            type="checkbox"
            checked={!!align}
            disabled={!canAlign}
            onChange={(e) => setAlign(e.target.checked ? 'pad' : null)}
          />
          <div>
            <div>Align bar 1 to the grid</div>
            <div className="muted small">
              {gridDirty ? 'Save the grid first.' : 'So a grid starting at 0:00 fits: no more fixing the first beat with a cue.'}
            </div>
            {align && (
              <div className="radios">
                <label>
                  <input type="radio" checked={align === 'pad'} onChange={() => setAlign('pad')} /> Pad (add a little silence, nothing lost)
                </label>
                <label>
                  <input type="radio" checked={align === 'trim'} onChange={() => setAlign('trim')} /> Trim (start exactly on bar 1, only cuts silence)
                </label>
              </div>
            )}
          </div>
        </label>
        <label className="fix-opt">
          <input type="checkbox" checked={loud} onChange={(e) => setLoud(e.target.checked)} />
          <div>
            <div>
              Loudness &amp; peaks{' '}
              <button className="linkish small" onClick={(e) => (e.preventDefault(), onOpenKb('loudness'))}>
                📖 why
              </button>
            </div>
            <div className="muted small">
              Now {m.lufs_integrated != null ? `${m.lufs_integrated.toFixed(1)} LUFS` : 'not measured'}
              {m.true_peak_dbtp != null && `, peak ${m.true_peak_dbtp > 0 ? '+' : ''}${m.true_peak_dbtp.toFixed(1)} dBTP`}
              {hot && ' · goes into the red'}
            </div>
            {loud && (
              <div className="radios">
                Target{' '}
                <select value={target} onChange={(e) => setTarget(+e.target.value)}>
                  {TARGETS.map((t) => (
                    <option key={t} value={t}>
                      {t} LUFS{t === -9 ? ' (club, safe)' : t === -12 ? ' (gentle)' : t === -8 ? ' (loud)' : ''}
                    </option>
                  ))}
                </select>{' '}
                · peaks kept under −1 dBTP
              </div>
            )}
          </div>
        </label>
      </div>

      {plan && (
        <div className="plan">
          {plan.align && <p>📏 {plan.align.note}</p>}
          {plan.loudness && <p>🔊 {plan.loudness.note}</p>}
          {plan.loudness && (
            <p className="muted small">
              Expected: {plan.loudness.expected_lufs} LUFS, peak ≤ {plan.loudness.expected_peak_dbtp} dBTP
            </p>
          )}
          {plan.cannot_fix?.length > 0 && (
            <ul className="cannot">
              {plan.cannot_fix.map((c: string, i: number) => (
                <li key={i}>⚠ {c}</li>
              ))}
            </ul>
          )}
          {!plan.changes_anything && <p className="muted">Nothing to change with these settings.</p>}
        </div>
      )}

      {preview && r && (
        <div className="ab">
          <div className="ab-switch">
            <button className={which === 'original' ? 'on' : ''} onClick={() => switchTo('original')}>
              A · Original
            </button>
            <button className={which === 'fixed' ? 'on' : ''} onClick={() => switchTo('fixed')}>
              B · Corrected
            </button>
            <span className="muted small">
              Same 30 s from {Math.round(r.start_s)} s. Switch while it plays; trust your ears.
            </span>
          </div>
          <audio ref={player} controls autoPlay src={fixApi.fileUrl(preview.id, which === 'fixed' ? r.fixed : r.original)} />
        </div>
      )}

      <div className="ctl-group">
        <button disabled={!plan?.changes_anything || !!busy} onClick={() => run('preview')}>
          Preview A/B
        </button>
        <button className="primary" disabled={!plan?.changes_anything || !!busy} onClick={() => run('apply')}>
          Apply &amp; save corrected file
        </button>
        {busy && <span className="muted small">{busy}</span>}
      </div>
      {result && <p className="ok-line">✓ {result}</p>}
    </section>
  )
}
