import { useEffect, useState } from 'react'
import { cratesApi, type CrateIn, type Track } from '../api/client'
import {
  FAMILIES,
  FAMILY_SLOTS,
  LANGUAGES,
  SLOTS,
  STYLES,
  SURE,
  VERSIONS,
  crateLabel,
  crateSegments,
  type Family,
} from '../lib/crates'

/** Where the track sits in your sets: the sorter's call and why, and a picker to set your own. */
export function CratePicker(props: {
  track: Track
  onChanged: (t: Track) => void
  onError: (msg: string) => void
}) {
  const c = props.track.crate
  const [draft, setDraft] = useState<CrateIn>(blank(c))
  const [editing, setEditing] = useState(false)
  useEffect(() => {
    setDraft(blank(props.track.crate))
    setEditing(false)
  }, [props.track.id, props.track.crate])

  async function save(body: CrateIn) {
    try {
      props.onChanged(await cratesApi.set(props.track.id, body))
    } catch (e) {
      props.onError(e instanceof Error ? e.message : String(e))
    }
  }
  async function backToAuto() {
    try {
      props.onChanged(await cratesApi.clear(props.track.id))
    } catch (e) {
      props.onError(e instanceof Error ? e.message : String(e))
    }
  }

  const fam = draft.family
  const styles = Object.entries(STYLES[fam] ?? {}).filter(
    ([, [, slot]]) => !draft.slot || !slot || slot === draft.slot,
  )
  const guess = c && c.source === 'auto' && c.confidence < SURE

  return (
    <div className="crate-box">
      <div className="crate-head">
        <span className="crate-path">{crateLabel(crateSegments(c).join('/'))}</span>
        {c?.source === 'user' ? (
          <span className="crate-tag mine">set by you</span>
        ) : guess ? (
          <span className="crate-tag guess">guess · check it</span>
        ) : c ? (
          <span className="crate-tag">auto</span>
        ) : null}
        {c?.energy != null && (
          <span className="crate-energy" title={c.energy_src === 'mik' ? 'Mixed In Key energy' : 'Estimated from the sound (fitted on your Mixed In Key tracks)'}>
            ⚡ {c.energy.toFixed(c.energy % 1 ? 1 : 0)}
            {c.energy_src === 'sound' && <span className="muted"> est.</span>}
          </span>
        )}
      </div>
      {c && c.reasons.length > 0 && (
        <ul className="crate-why">
          {c.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      {!c && <p className="muted small">Not sorted yet: use "Sort again" in the sidebar.</p>}

      {!editing ? (
        <div className="crate-actions">
          <button className="chip-btn" onClick={() => setEditing(true)}>
            ✎ Move to another crate
          </button>
          {guess && (
            <button className="chip-btn" onClick={() => save(blank(c))} title="Keep the sorter's guess as your own choice">
              ✓ Right
            </button>
          )}
          {c?.source === 'user' && (
            <button className="chip-btn" onClick={backToAuto} title="Let the sorter decide again next time">
              ↺ Back to automatic
            </button>
          )}
        </div>
      ) : (
        <div className="crate-form">
          <div className="crate-families">
            {FAMILIES.filter(([k]) => k !== 'unsorted').map(([k, label, icon]) => (
              <button
                key={k}
                className={`chip-btn ${fam === k ? 'on' : ''}`}
                onClick={() => setDraft({ family: k as Family })}
              >
                {icon} {label}
              </button>
            ))}
          </div>
          {fam === 'club_pop' && (
            <>
              <Row label="Language" value={draft.language} options={LANGUAGES} onPick={(language) => setDraft({ ...draft, language })} />
              <Row label="Version" value={draft.version} options={VERSIONS} onPick={(version) => setDraft({ ...draft, version })} />
            </>
          )}
          {FAMILY_SLOTS[fam] && (
            <Row
              label="Slot"
              value={draft.slot}
              options={Object.fromEntries(FAMILY_SLOTS[fam].map((s) => [s, SLOTS[s]]))}
              onPick={(slot) => setDraft({ ...draft, slot, style: fam === 'house' ? null : draft.style })}
            />
          )}
          {styles.length > 0 && (
            <Row
              label="Style"
              value={draft.style}
              options={Object.fromEntries(styles.map(([k, [l]]) => [k, l]))}
              onPick={(style) =>
                setDraft({ ...draft, style, slot: fam === 'house' ? (STYLES.house[style!]?.[1] as CrateIn['slot']) : draft.slot })
              }
            />
          )}
          <div className="crate-actions">
            <button className="primary-btn" onClick={() => save(draft)}>
              Save
            </button>
            <button className="chip-btn" onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function blank(c: Track['crate']): CrateIn {
  if (!c || c.family === 'unsorted') return { family: 'house' }
  return {
    family: c.family,
    slot: c.slot ?? null,
    style: c.family === 'club_pop' && c.style !== 'hip_hop' ? null : c.style ?? null,
    language: c.language ?? null,
    version: c.version ?? null,
  }
}

function Row<T extends string>(props: {
  label: string
  value: T | null | undefined
  options: Record<string, string>
  onPick: (v: any) => void
}) {
  return (
    <div className="crate-row">
      <span className="muted small">{props.label}</span>
      {Object.entries(props.options).map(([k, l]) => (
        <button
          key={k}
          className={`chip-btn ${props.value === k ? 'on' : ''}`}
          onClick={() => props.onPick(props.value === k ? null : (k as T))}
        >
          {l}
        </button>
      ))}
    </div>
  )
}
