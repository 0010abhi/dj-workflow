import { useCallback, useEffect, useState } from 'react'
import { archiveApi, waitForJob, type ArchiveEntry } from '../api/client'
import { when } from '../lib/format'

/** Originals replaced by corrected files: why, what replaced them; restore or delete for good. */
export function ArchiveView(props: { onChanged: () => void; onError: (m: string) => void; onOpenKb: (s: string) => void }) {
  const { onChanged, onError } = props
  const [items, setItems] = useState<ArchiveEntry[] | null>(null)
  const [confirming, setConfirming] = useState<number | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const load = useCallback(() => archiveApi.list().then(setItems, (e) => onError(e.message)), [onError])
  useEffect(() => {
    load()
  }, [load])

  const restore = async (a: ArchiveEntry) => {
    setBusy(a.id)
    try {
      const j = await waitForJob(await archiveApi.restore(a.id))
      if (j.status === 'error') throw new Error(j.error ?? 'restore failed')
      await load()
      onChanged()
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }
  const remove = async (a: ArchiveEntry) => {
    setBusy(a.id)
    try {
      await archiveApi.remove(a.id)
      setConfirming(null)
      await load()
    } catch (e: any) {
      onError(e.message)
    } finally {
      setBusy(null)
    }
  }

  if (!items) return <div className="empty">Loading…</div>
  const total = items.reduce((s, a) => s + (a.size ?? 0), 0)
  return (
    <div className="groups">
      <p className="hint group-hint">
        When you save a corrected file, the original comes here with the reason. <b>Restore</b> brings it back (the corrected
        file is archived instead). <b>Delete for good</b> once you've played the new version and you're sure: that can't be
        undone. <button className="linkish" onClick={() => props.onOpenKb('archive')}>📖 Archive &amp; backups</button>
      </p>
      {!items.length && <div className="empty">Nothing archived. Corrected tracks will put their originals here.</div>}
      {items.length > 0 && (
        <p className="muted small">
          {items.length} originals · {(total / 1e6).toFixed(0)} MB
        </p>
      )}
      {items.map((a) => (
        <section key={a.id} className="group-card archive-card">
          <header>
            <span className="group-title">
              {a.artist ? `${a.artist} — ` : ''}
              {a.title ?? a.original_path.split('/').pop()}
            </span>
            <span className="muted small">{when(a.archived_at)}</span>
          </header>
          <div className="archive-body">
            <div>{a.reason}</div>
            <div className="muted small" title={a.archived_path}>
              Original: {a.original_path.split('/').pop()} {a.size != null && `· ${(a.size / 1e6).toFixed(1)} MB`}
              {!a.exists && ' · file missing'}
            </div>
            {a.replaced_by && (
              <div className="muted small" title={a.replaced_by}>
                Replaced by: {a.replaced_by.split('/').pop()}
              </div>
            )}
          </div>
          <div className="ctl-group archive-actions">
            <button disabled={busy === a.id || !a.exists} onClick={() => restore(a)}>
              Restore original
            </button>
            {confirming === a.id ? (
              <>
                <button className="danger" disabled={busy === a.id} onClick={() => remove(a)}>
                  Yes, delete for good
                </button>
                <button onClick={() => setConfirming(null)}>Cancel</button>
              </>
            ) : (
              <button disabled={busy === a.id} onClick={() => setConfirming(a.id)}>
                Delete for good…
              </button>
            )}
          </div>
        </section>
      ))}
    </div>
  )
}
