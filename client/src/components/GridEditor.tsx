import { useCallback, useEffect, useRef, useState } from 'react'
import { api, gridApi, waitForJob, type GridState, type Track } from '../api/client'
import { displayTitle, mmss } from '../lib/format'
import { FixPanel } from './FixPanel'

const VERDICT: Record<string, { label: string; cls: string; hint: string }> = {
  tight: { label: 'Tight', cls: 'gA', hint: 'Kicks sit within ~10 ms of a straight grid: sync will hold.' },
  loose: { label: 'Loose', cls: 'gB', hint: 'Within ~25 ms: fine to mix, watch long blends.' },
  off_grid: { label: 'Off grid', cls: 'gD', hint: 'Drifts: live drums, tempo changes or a pitched copy. One straight grid can\'t fit.' },
  unknown: { label: 'No steady kick', cls: 'gnone', hint: 'Not enough kicks to judge (ambient, breaks, intros).' },
}
const ZOOMS = [2, 4, 8, 16]

interface Props {
  track: Track
  onClose: () => void
  onChanged: () => void
  onError: (m: string) => void
  onOpenKb: (slug: string) => void
}

/** Beatgrid editor: overview (3-band waveform + drift), sample-accurate zoom, grid controls,
 *  metronome audition, and the fixes that write a corrected file. */
export function GridEditor({ track, onClose, onChanged, onError, onOpenKb }: Props) {
  const [state, setState] = useState<GridState | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [bpm, setBpm] = useState<number | null>(null)
  const [downbeat, setDownbeat] = useState<number | null>(null)
  const [pcm, setPcm] = useState<{ data: Float32Array; sr: number } | null>(null)
  const [bars, setBars] = useState(4)
  const [viewStart, setViewStart] = useState(0)
  const [playhead, setPlayhead] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [metronome, setMetronome] = useState(true)
  const audio = useRef<HTMLAudioElement | null>(null)

  const analysis = state?.analysis as Record<string, any> | null | undefined
  const eff = state?.effective as { bpm?: number; downbeat_s?: number; source?: string } | null | undefined
  const period = bpm ? 60 / bpm : null
  const dirty = !!eff && (bpm !== eff.bpm || downbeat !== eff.downbeat_s)
  const duration = analysis?.duration_s ?? track.duration ?? 0

  // ---------------------------------------------------------------- load
  const load = useCallback(async () => {
    const s = await gridApi.get(track.id)
    setState(s)
    const e = s.effective as any
    if (e?.bpm) {
      setBpm(e.bpm)
      setDownbeat(e.downbeat_s)
      setViewStart(Math.max(0, e.downbeat_s - 60 / e.bpm))
    }
    return s
  }, [track.id])

  const analyse = useCallback(async () => {
    setBusy('Analysing the beatgrid (5-10 s)…')
    try {
      const j = await waitForJob(await gridApi.analyse(track.id))
      if (j.status === 'error') onError(`Grid analysis failed: ${j.error}`)
      await load()
      onChanged()
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }, [track.id, load, onChanged, onError])

  useEffect(() => {
    load()
      .then((s) => {
        if (!s.analysis || s.stale) analyse()
      })
      .catch((e) => onError(e.message))
  }, [load, analyse, onError])

  // decode the audio once, in the browser, for the sample-accurate zoom
  useEffect(() => {
    let cancelled = false
    const ctx = new AudioContext()
    fetch(api.audioUrl(track.id))
      .then((r) => r.arrayBuffer())
      .then((b) => ctx.decodeAudioData(b))
      .then((buf) => {
        if (cancelled) return
        const n = buf.length
        const mono = new Float32Array(n)
        for (let c = 0; c < buf.numberOfChannels; c++) {
          const ch = buf.getChannelData(c)
          for (let i = 0; i < n; i++) mono[i] += ch[i] / buf.numberOfChannels
        }
        setPcm({ data: mono, sr: buf.sampleRate })
      })
      .catch(() => !cancelled && onError('Could not decode the audio for the zoom view'))
      .finally(() => ctx.close())
    return () => {
      cancelled = true
    }
  }, [track.id, onError])

  // ---------------------------------------------------------------- playback + metronome
  const click = useRef<AudioContext | null>(null)
  const lastBeat = useRef<number>(-1)
  useEffect(() => {
    let raf = 0
    const tick = () => {
      const a = audio.current
      if (a) {
        setPlayhead(a.currentTime)
        if (metronome && !a.paused && period != null && downbeat != null) {
          const k = Math.floor((a.currentTime - downbeat) / period + 0.02)
          if (k !== lastBeat.current) {
            lastBeat.current = k
            beep(click, ((k % 4) + 4) % 4 === 0)
          }
        }
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [metronome, period, downbeat])

  const playFrom = (t: number) => {
    const a = audio.current
    if (!a) return
    a.currentTime = Math.max(0, t)
    lastBeat.current = -999
    a.play()
  }
  const togglePlay = () => {
    const a = audio.current
    if (!a) return
    if (a.paused) playFrom(Math.max(viewStart, a.currentTime >= viewStart && a.currentTime < viewEnd ? a.currentTime : viewStart))
    else a.pause()
  }

  // ---------------------------------------------------------------- view window
  const viewLen = period ? bars * 4 * period : 8
  const viewEnd = viewStart + viewLen
  const goBar1 = () => downbeat != null && period && setViewStart(Math.max(0, downbeat - period))
  const move = (n: number) => setViewStart((v) => Math.min(Math.max(0, v + n * (period ?? 0.5) * 4), Math.max(0, duration - viewLen)))

  // ---------------------------------------------------------------- edits
  const shiftDownbeat = (d: number) => setDownbeat((x) => (x == null ? x : Math.max(0, +(x + d).toFixed(4))))
  const save = async () => {
    if (bpm == null || downbeat == null) return
    setBusy('Saving grid…')
    try {
      setState(await gridApi.save(track.id, bpm, downbeat))
      onChanged()
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }
  const reset = async () => {
    setBusy('Resetting…')
    try {
      const s = await gridApi.reset(track.id)
      setState(s)
      const e = s.effective as any
      setBpm(e?.bpm ?? null)
      setDownbeat(e?.downbeat_s ?? null)
      onChanged()
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const v = VERDICT[analysis?.verdict ?? ''] ?? null
  return (
    <div className="editor">
      <header className="editor-head">
        <div>
          <div className="editor-title">{displayTitle(track)}</div>
          <div className="muted small">
            {track.artist} · {mmss(duration)}
          </div>
        </div>
        <div className="editor-head-right">
          {v && (
            <span className={`verdict ${v.cls}`} title={v.hint}>
              {v.label}
            </span>
          )}
          <button className="linkish" onClick={() => onOpenKb('beatgrids')}>
            📖 How beatgrids work
          </button>
          <button className="icon-btn" onClick={onClose} aria-label="Close editor">
            ✕
          </button>
        </div>
      </header>

      {busy && <div className="busy">{busy}</div>}
      {!analysis && !busy && (
        <div className="empty">
          <button onClick={analyse}>Analyse beatgrid</button>
        </div>
      )}

      {analysis && (
        <>
          <Overview
            analysis={analysis}
            bpm={bpm}
            downbeat={downbeat}
            viewStart={viewStart}
            viewEnd={viewEnd}
            playhead={playhead}
            onSeek={(t) => setViewStart(Math.max(0, t - viewLen / 2))}
          />
          <Drift curve={analysis.drift_curve_ms ?? []} duration={duration} />
          <div className="stats">
            <Stat label="BPM" value={analysis.bpm != null ? String(analysis.bpm) : '—'} hint={track.bpm ? `tag says ${track.bpm}` : undefined} />
            <Stat label="Bar 1 (analysed)" value={analysis.downbeat_s != null ? `${analysis.downbeat_s.toFixed(3)} s` : '—'} />
            <Stat label="Kick vs grid" value={analysis.off_grid_p50_ms != null ? `${analysis.off_grid_p50_ms} ms` : '—'} hint="median distance of the kicks from the grid" />
            <Stat label="Drift" value={analysis.wander_ms != null ? `${analysis.wander_ms} ms` : '—'} hint="how far the beats wander over time" />
            <Stat label="Music starts" value={analysis.music_starts_s != null ? `${analysis.music_starts_s.toFixed(2)} s` : '—'} />
          </div>

          <Zoom
            pcm={pcm}
            bpm={bpm}
            downbeat={downbeat}
            t0={viewStart}
            t1={viewEnd}
            playhead={playhead}
            onClick={(t) => playFrom(t)}
          />

          <div className="grid-controls">
            <div className="ctl-group">
              <button onClick={togglePlay}>{playing ? '❚❚ Pause' : '▶ Play view'}</button>
              <label className="check">
                <input type="checkbox" checked={metronome} onChange={(e) => setMetronome(e.target.checked)} /> Click on beats
              </label>
              <span className="muted small">{mmss(playhead)}.{String(Math.floor((playhead % 1) * 1000)).padStart(3, '0')}</span>
            </div>
            <div className="ctl-group">
              <button onClick={() => move(-1)} title="Back one bar">◀ bar</button>
              <button onClick={goBar1}>Go to bar 1</button>
              <button onClick={() => move(1)} title="Forward one bar">bar ▶</button>
              <select value={bars} onChange={(e) => setBars(+e.target.value)} aria-label="Zoom">
                {ZOOMS.map((z) => (
                  <option key={z} value={z}>
                    {z} bars
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid-controls">
            <div className="ctl-group">
              <span className="ctl-label">Bar 1</span>
              <button onClick={() => period && shiftDownbeat(-period)} title="Bar 1 one beat earlier">◀ beat</button>
              <button onClick={() => shiftDownbeat(-0.01)}>−10 ms</button>
              <button onClick={() => shiftDownbeat(-0.001)}>−1</button>
              <span className="mono">{downbeat != null ? downbeat.toFixed(3) : '—'} s</span>
              <button onClick={() => shiftDownbeat(0.001)}>+1</button>
              <button onClick={() => shiftDownbeat(0.01)}>+10 ms</button>
              <button onClick={() => period && shiftDownbeat(period)} title="Bar 1 one beat later">beat ▶</button>
              <button onClick={() => setDownbeat(+playhead.toFixed(4))} title="Put bar 1 where the playhead is">Set at playhead</button>
            </div>
            <div className="ctl-group">
              <span className="ctl-label">BPM</span>
              <input
                className="bpm-input"
                type="number"
                step={0.01}
                min={40}
                max={250}
                value={bpm ?? ''}
                onChange={(e) => setBpm(e.target.value ? +e.target.value : null)}
              />
              <button onClick={() => bpm && setBpm(+(bpm * 2).toFixed(3))}>×2</button>
              <button onClick={() => bpm && setBpm(+(bpm / 2).toFixed(3))}>×½</button>
              <button onClick={() => bpm && setBpm(Math.round(bpm))} title="Produced tracks sit on whole BPMs">Whole</button>
            </div>
            <div className="ctl-group">
              <button className="primary" disabled={!dirty || !!busy} onClick={save}>
                Save grid
              </button>
              {eff?.source === 'you' && (
                <button onClick={reset} disabled={!!busy}>
                  Reset to analysed
                </button>
              )}
              <span className="muted small">
                {dirty ? 'Unsaved changes' : eff?.source === 'you' ? 'Your grid is in use' : 'Analysed grid in use'}
              </span>
            </div>
          </div>
          {v && <p className="hint">{v.hint}</p>}

          <FixPanel
            track={track}
            gridDirty={dirty}
            onDone={async () => {
              await load()
              onChanged()
            }}
            onError={onError}
            onOpenKb={onOpenKb}
          />
        </>
      )}

      <audio
        ref={audio}
        src={api.audioUrl(track.id)}
        preload="auto"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
      />
    </div>
  )
}

function beep(ctxRef: React.MutableRefObject<AudioContext | null>, accent: boolean) {
  ctxRef.current ??= new AudioContext()
  const ctx = ctxRef.current
  const o = ctx.createOscillator()
  const g = ctx.createGain()
  o.frequency.value = accent ? 1760 : 1100
  g.gain.setValueAtTime(accent ? 0.35 : 0.2, ctx.currentTime)
  g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.05)
  o.connect(g).connect(ctx.destination)
  o.start()
  o.stop(ctx.currentTime + 0.06)
}

function Stat(p: { label: string; value: string; hint?: string }) {
  return (
    <div className="stat" title={p.hint}>
      <div className="muted small">{p.label}</div>
      <div className="stat-value">{p.value}</div>
      {p.hint && <div className="faint small">{p.hint}</div>}
    </div>
  )
}

// ---------------------------------------------------------------- canvases
function useCanvas(draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void, deps: unknown[]) {
  const ref = useRef<HTMLCanvasElement | null>(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    const dpr = window.devicePixelRatio || 1
    const w = c.clientWidth
    const h = c.clientHeight
    c.width = w * dpr
    c.height = h * dpr
    const ctx = c.getContext('2d')!
    ctx.scale(dpr, dpr)
    ctx.clearRect(0, 0, w, h)
    draw(ctx, w, h)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return ref
}

function bandColor(low: number, mid: number, high: number) {
  // Rekordbox-style: bass blue, mids amber, highs white
  const r = Math.min(255, 40 + mid * 215 + high * 120)
  const g = Math.min(255, 60 + mid * 130 + high * 160 + low * 40)
  const b = Math.min(255, 90 + low * 165 + high * 140)
  return `rgb(${r | 0},${g | 0},${b | 0})`
}

function Overview(p: {
  analysis: Record<string, any>
  bpm: number | null
  downbeat: number | null
  viewStart: number
  viewEnd: number
  playhead: number
  onSeek: (t: number) => void
}) {
  const wf = p.analysis.waveform as { peak: number[]; low: number[]; mid: number[]; high: number[] }
  const dur = p.analysis.duration_s as number
  const ref = useCanvas(
    (ctx, w, h) => {
      const n = wf.peak.length
      const bw = w / n
      for (let i = 0; i < n; i++) {
        const a = wf.peak[i] * (h / 2 - 2)
        ctx.fillStyle = bandColor(wf.low[i], wf.mid[i], wf.high[i])
        ctx.fillRect(i * bw, h / 2 - a, Math.max(1, bw), a * 2)
      }
      // phrase lines (every 16 bars) + bar 1
      if (p.bpm && p.downbeat != null) {
        const phrase = (16 * 4 * 60) / p.bpm
        ctx.fillStyle = 'rgba(255,255,255,0.18)'
        for (let t = p.downbeat; t < dur; t += phrase) ctx.fillRect((t / dur) * w, 0, 1, h)
        ctx.fillStyle = '#ff4d5e'
        ctx.fillRect((p.downbeat / dur) * w - 1, 0, 2, h)
      }
      ctx.fillStyle = 'rgba(77,124,255,0.18)'
      ctx.strokeStyle = 'rgba(77,124,255,0.9)'
      const x0 = (p.viewStart / dur) * w
      const x1 = (p.viewEnd / dur) * w
      ctx.fillRect(x0, 0, Math.max(2, x1 - x0), h)
      ctx.strokeRect(x0, 0.5, Math.max(2, x1 - x0), h - 1)
      ctx.fillStyle = '#fff'
      ctx.fillRect((p.playhead / dur) * w, 0, 1, h)
    },
    [wf, dur, p.bpm, p.downbeat, p.viewStart, p.viewEnd, p.playhead],
  )
  return (
    <canvas
      ref={ref}
      className="overview"
      title="Whole track. Bass blue, mids amber, highs white. Lines every 16 bars; red = bar 1. Click to look there."
      onClick={(e) => {
        const r = e.currentTarget.getBoundingClientRect()
        p.onSeek(((e.clientX - r.left) / r.width) * dur)
      }}
    />
  )
}

function Drift({ curve, duration }: { curve: (number | null)[]; duration: number }) {
  const ref = useCanvas(
    (ctx, w, h) => {
      const range = 40
      const y = (ms: number) => h / 2 - (Math.max(-range, Math.min(range, ms)) / range) * (h / 2 - 2)
      ctx.fillStyle = 'rgba(255,255,255,0.06)'
      ctx.fillRect(0, y(10), w, y(-10) - y(10))
      ctx.fillStyle = 'rgba(255,255,255,0.25)'
      ctx.fillRect(0, h / 2, w, 1)
      const n = curve.length
      for (let i = 0; i < n; i++) {
        const v = curve[i]
        if (v == null) continue
        const x = (i / n) * w
        ctx.fillStyle = Math.abs(v) > 25 ? '#ff4d5e' : Math.abs(v) > 10 ? '#ffc940' : '#3ddc84'
        ctx.fillRect(x, Math.min(y(v), h / 2), Math.max(2, w / n - 1), Math.abs(y(v) - h / 2) || 1)
      }
    },
    [curve, duration],
  )
  return <canvas ref={ref} className="drift" title="Drift: where the kicks sit vs the grid over the track (±40 ms). Grey band = within 10 ms." />
}

function Zoom(p: {
  pcm: { data: Float32Array; sr: number } | null
  bpm: number | null
  downbeat: number | null
  t0: number
  t1: number
  playhead: number
  onClick: (t: number) => void
}) {
  const ref = useCanvas(
    (ctx, w, h) => {
      const span = p.t1 - p.t0
      const x = (t: number) => ((t - p.t0) / span) * w
      if (p.pcm) {
        const { data, sr } = p.pcm
        const s0 = Math.floor(p.t0 * sr)
        const per = (span * sr) / w
        ctx.fillStyle = '#4d7cff'
        for (let px = 0; px < w; px++) {
          const a = Math.max(0, Math.floor(s0 + px * per))
          const b = Math.min(data.length, Math.floor(s0 + (px + 1) * per))
          let lo = 0
          let hi = 0
          for (let i = a; i < b; i++) {
            const v = data[i]
            if (v < lo) lo = v
            if (v > hi) hi = v
          }
          ctx.fillRect(px, h / 2 - hi * (h / 2 - 4), 1, Math.max(1, (hi - lo) * (h / 2 - 4)))
        }
      } else {
        ctx.fillStyle = '#888'
        ctx.font = '12px system-ui'
        ctx.fillText('Loading audio…', 10, 20)
      }
      if (p.bpm && p.downbeat != null) {
        const period = 60 / p.bpm
        const k0 = Math.floor((p.t0 - p.downbeat) / period)
        const k1 = Math.ceil((p.t1 - p.downbeat) / period)
        ctx.font = '10px system-ui'
        for (let k = k0; k <= k1; k++) {
          const t = p.downbeat + k * period
          const isBar = ((k % 4) + 4) % 4 === 0
          ctx.fillStyle = k === 0 ? '#ff4d5e' : isBar ? 'rgba(255,255,255,0.85)' : 'rgba(255,255,255,0.3)'
          ctx.fillRect(x(t) - (isBar ? 1 : 0), 0, isBar ? 2 : 1, h)
          if (isBar) {
            ctx.fillStyle = k === 0 ? '#ff4d5e' : '#ddd'
            ctx.fillText(k >= 0 ? `${k / 4 + 1}` : 'pre', x(t) + 3, 11)
          }
        }
      }
      ctx.fillStyle = '#ffc940'
      ctx.fillRect(x(p.playhead), 0, 1, h)
    },
    [p.pcm, p.bpm, p.downbeat, p.t0, p.t1, p.playhead],
  )
  return (
    <canvas
      ref={ref}
      className="zoom"
      title="Zoom. Red line = bar 1, white = bars, grey = beats, yellow = playhead. Click to play from there."
      onClick={(e) => {
        const r = e.currentTarget.getBoundingClientRect()
        p.onClick(p.t0 + ((e.clientX - r.left) / r.width) * (p.t1 - p.t0))
      }}
    />
  )
}

