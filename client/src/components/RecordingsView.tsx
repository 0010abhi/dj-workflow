import { useCallback, useEffect, useMemo, useState } from 'react'
import { recordingsApi, waitForJob, type RecCopy, type Recording } from '../api/client'
import { mmss } from '../lib/format'

type Verdict = 'ready' | 'cleanup' | 'idea' | 'unknown'
const VERDICTS: { id: Verdict; label: string; cls: string }[] = [
  { id: 'ready', label: 'Usable as-is', cls: 'gA' },
  { id: 'cleanup', label: 'Usable after cleanup', cls: 'gB' },
  { id: 'idea', label: 'Idea only: re-record', cls: 'gD' },
  { id: 'unknown', label: 'Not checked', cls: 'gnone' },
]
const KINDS = ['idea', 'singing', 'guitar', 'instrument', 'sample', 'speech', 'other'] as const
const REASON: Record<RecCopy['reason'], string> = {
  same_file: 'the same file again',
  same_audio: 'the same take as another file (shared / converted)',
  older_edit: 'an older version, before you edited it in Voice Memos',
}

const verdictOf = (r: Recording): Verdict => (r.assessment?.verdict as Verdict) ?? 'unknown'

function recordedAt(r: Recording) {
  if (!r.recorded_at) return 'undated'
  const d = new Date(r.recorded_at)
  return d.toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** 08_Recordings: your own voice memos, one copy each, graded for production use. */
export function RecordingsView(props: { query: string; onError: (m: string) => void; onOpenKb: (slug: string) => void }) {
  const { onError } = props
  const [items, setItems] = useState<Recording[] | null>(null)
  const [verdict, setVerdict] = useState<Verdict | 'all'>('all')
  const [kind, setKind] = useState<string>('all')
  const [open, setOpen] = useState<number | null>(null)
  const [playing, setPlaying] = useState<number | null>(null)
  const [importing, setImporting] = useState<string | null>(null)
  const [lastImport, setLastImport] = useState<string | null>(null)
  const [copies, setCopies] = useState<Record<number, RecCopy[]>>({})

  const load = useCallback(() => recordingsApi.list().then(setItems, (e) => onError(e.message)), [onError])
  useEffect(() => {
    load()
  }, [load])

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const r of items ?? []) c[verdictOf(r)] = (c[verdictOf(r)] ?? 0) + 1
    return c
  }, [items])
  const skipped = useMemo(() => (items ?? []).reduce((n, r) => n + r.copies, 0), [items])

  const list = useMemo(() => {
    const q = props.query.trim().toLowerCase()
    return (items ?? []).filter(
      (r) =>
        (verdict === 'all' || verdictOf(r) === verdict) &&
        (kind === 'all' || (kind === 'none' ? !r.kind : r.kind === kind)) &&
        (!q || [r.title, r.notes, recordedAt(r), r.assessment?.summary].join(' ').toLowerCase().includes(q)),
    )
  }, [items, verdict, kind, props.query])

  const patch = (r: Recording, body: Partial<Pick<Recording, 'title' | 'kind' | 'notes'>>) =>
    recordingsApi.patch(r.id, body as never).then(
      (n) => setItems((all) => all?.map((x) => (x.id === n.id ? n : x)) ?? null),
      (e) => onError(e.message),
    )

  const runImport = async () => {
    try {
      setImporting('Starting…')
      const job = await recordingsApi.import()
      const done = await waitForJob(job, (j) => setImporting(j.status === 'queued' ? 'Waiting for the worker…' : 'Importing and measuring…'), 1500)
      if (done.status === 'error') throw new Error(done.error ?? 'import failed')
      const r = done.result as { new: number; updated: number; already: number; copies: number; errors: string[] }
      setLastImport(
        `${r.new} new · ${r.updated} updated (edited in Voice Memos) · ${r.already} already here · ${r.copies} duplicate${r.copies === 1 ? '' : 's'} skipped` +
          (r.errors.length ? ` · ${r.errors.length} unreadable` : ''),
      )
      await load()
    } catch (e) {
      onError((e as Error).message)
    } finally {
      setImporting(null)
    }
  }

  const toggle = (r: Recording) => {
    setOpen(open === r.id ? null : r.id)
    if (r.copies && !copies[r.id])
      recordingsApi.copies(r.id).then((c) => setCopies((m) => ({ ...m, [r.id]: c })), (e) => onError(e.message))
  }

  if (!items) return <div className="empty">Loading…</div>
  return (
    <div className="recordings">
      <div className="rec-head">
        <div className="rec-filters">
          <button className={`chip-btn ${verdict === 'all' ? 'on' : ''}`} onClick={() => setVerdict('all')}>
            All <span className="muted">{items.length}</span>
          </button>
          {VERDICTS.filter((v) => counts[v.id]).map((v) => (
            <button key={v.id} className={`chip-btn ${verdict === v.id ? 'on' : ''}`} onClick={() => setVerdict(v.id)}>
              <span className={`verdict-mini ${v.cls}`} /> {v.label} <span className="muted">{counts[v.id]}</span>
            </button>
          ))}
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="all">Any kind</option>
            <option value="none">Not labelled</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </div>
        <div className="rec-actions">
          <button className="linkish small" onClick={() => props.onOpenKb('recordings')}>
            📖 Recording better takes
          </button>
          <button className="primary-btn" disabled={!!importing} onClick={runImport}>
            {importing ?? '⤓ Import new memos'}
          </button>
        </div>
      </div>
      <p className="hint group-hint">
        Copy the Voice Memos folder into <code>08_Recordings/Voice Memos</code> whenever you like and press Import: only new
        memos are added. Same files, re-encoded copies and older edits are skipped
        {skipped ? ` (${skipped} skipped so far)` : ''}. Voice Memos keeps titles encrypted, so name your takes here.
        {lastImport && <span className="rec-last"> Last import: {lastImport}</span>}
      </p>
      {playing != null && (
        <audio className="prod-audio" src={recordingsApi.audioUrl(playing)} controls autoPlay onEnded={() => setPlaying(null)} />
      )}
      <div className="rec-list">
        {list.map((r) => {
          const v = VERDICTS.find((x) => x.id === verdictOf(r))!
          const m = r.measurements as Record<string, number | string | boolean | null> | null
          return (
            <div key={r.id} className={`rec-row ${open === r.id ? 'open' : ''}`}>
              <div className="rec-main" onClick={() => toggle(r)}>
                <button
                  className={`rec-play ${playing === r.id ? 'on' : ''}`}
                  title="Play"
                  onClick={(e) => {
                    e.stopPropagation()
                    setPlaying(playing === r.id ? null : r.id)
                  }}
                >
                  {playing === r.id ? '■' : '▶'}
                </button>
                <span className="rec-date muted small">{recordedAt(r)}</span>
                <input
                  className="rec-title"
                  defaultValue={r.title ?? ''}
                  placeholder="Untitled: click to name"
                  onClick={(e) => e.stopPropagation()}
                  onBlur={(e) => e.target.value !== (r.title ?? '') && patch(r, { title: e.target.value })}
                  onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
                />
                <span className="rec-dur mono">{r.duration ? mmss(r.duration) : ''}</span>
                <select
                  className="rec-kind"
                  value={r.kind ?? ''}
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => patch(r, { kind: e.target.value as Recording['kind'] })}
                >
                  <option value="">kind…</option>
                  {KINDS.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
                <span className="rec-summary muted small">{r.error ? 'could not be read' : r.assessment?.summary}</span>
                {r.copies > 0 && <span className="chip tiny" title="Duplicates skipped at import">×{r.copies + 1}</span>}
                <span className={`verdict ${v.cls}`}>{v.label}</span>
              </div>
              {open === r.id && (
                <div className="rec-detail">
                  {r.error && <p className="cannot">{r.error}</p>}
                  {r.assessment?.issues.length ? (
                    <ul className="rec-issues">
                      {r.assessment.issues.map((i) => (
                        <li key={i.code} className={`sev-${i.severity}`}>
                          <b>{i.message}</b>
                          {i.fix && <span className="muted"> {i.fix}</span>}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    r.assessment && <p className="muted">Clean: no clipping, quiet background, no hum.</p>
                  )}
                  {m && (
                    <div className="stats">
                      <Stat label="Peak" value={`${m.peak_dbfs} dBFS`} />
                      <Stat label="Background" value={`${m.snr_db} dB below`} hint="signal-to-noise" />
                      <Stat label="Loudness" value={m.lufs != null ? `${m.lufs} LUFS` : '–'} />
                      <Stat label="Top end" value={`${(Number(m.ceiling_hz) / 1000).toFixed(1)} kHz`} />
                      <Stat label="Key" value={(m.key as string) ?? '–'} hint={m.key_confidence != null ? `confidence ${m.key_confidence}` : undefined} />
                      <Stat label="Tempo" value={m.tempo ? `${m.tempo} BPM` : '–'} />
                      <Stat label="Channels" value={m.stereo ? 'stereo' : 'mono'} />
                    </div>
                  )}
                  <textarea
                    className="rec-notes"
                    placeholder="Notes: lyrics, chords, what this idea is for…"
                    defaultValue={r.notes ?? ''}
                    onBlur={(e) => e.target.value !== (r.notes ?? '') && patch(r, { notes: e.target.value })}
                  />
                  {copies[r.id]?.length ? (
                    <div className="small muted">
                      Not imported again ({copies[r.id].length}):
                      <ul className="rec-copies">
                        {copies[r.id].map((c) => (
                          <li key={c.source_path}>
                            <code>{c.source_path.split('/').pop()}</code>: {REASON[c.reason]}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <div className="small faint">
                    {r.filename}
                    {r.updated_at ? ' · updated from a newer edit in Voice Memos' : ''}
                  </div>
                </div>
              )}
            </div>
          )
        })}
        {!list.length && <div className="empty">Nothing matches.</div>}
      </div>
    </div>
  )
}

function Stat(p: { label: string; value: string; hint?: string }) {
  return (
    <div className="stat" title={p.hint}>
      <div className="muted small">{p.label}</div>
      <div className="stat-value">{p.value}</div>
    </div>
  )
}
