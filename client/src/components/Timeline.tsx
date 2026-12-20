import type { ActivityEvent } from '../api/client'
import { when } from '../lib/format'

const ICON: Record<ActivityEvent['kind'], string> = {
  ingested: '⤓',
  duplicate: '⧉',
  edited: '✎',
  tagged: '#',
  untagged: '−',
  analysed: '◎',
  mik: '♪',
  kept: '★',
  grid: '📏',
  fixed: '⚒',
  restored: '↺',
  archived: '🗄',
}

/** Activity trail. With onOpen, it's the library-wide feed and each entry names its track. */
export function Timeline(props: { events: ActivityEvent[]; onOpen?: (trackId: number) => void }) {
  if (!props.events.length) return <p className="hint">No activity yet.</p>
  return (
    <ol className="timeline">
      {props.events.map((e) => (
        <li key={e.id} className={`ev ${e.kind}`}>
          <span className="ev-icon">{ICON[e.kind]}</span>
          <div className="ev-body">
            {props.onOpen && (
              <button className="ev-track" onClick={() => props.onOpen?.(e.track_id)}>
                {e.title || 'Untitled'}
                {e.artist ? ` — ${e.artist}` : ''}
              </button>
            )}
            <div className="ev-summary">{e.summary}</div>
            <div className="ev-meta">
              <span className={`pill ${e.actor}`}>{e.actor}</span> {when(e.ts)}
            </div>
          </div>
        </li>
      ))}
    </ol>
  )
}
