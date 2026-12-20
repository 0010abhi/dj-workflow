import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, cratesApi, waitForJob, type ActivityEvent, type Library, type Track } from './api/client'
import { ArchiveView } from './components/ArchiveView'
import { DetailPanel } from './components/DetailPanel'
import { GridEditor } from './components/GridEditor'
import { KnowledgeBase, useIssueArticles } from './components/KnowledgeBase'
import { GroupList, type Group } from './components/GroupList'
import { ProductionView } from './components/ProductionView'
import { RecordingsView } from './components/RecordingsView'
import { Player } from './components/Player'
import { ENERGY_BANDS, Sidebar, type Filter, type View } from './components/Sidebar'
import { Timeline } from './components/Timeline'
import { TrackTable, type SortKey } from './components/TrackTable'
import { displayTitle, sourceLabel } from './lib/format'
import { buildFolderTree, inFolder } from './lib/tree'
import { SURE, buildCrateTree, crateLabel, crateSegments, inCrate } from './lib/crates'

const RECENT_DAYS = 14

function sortValue(t: Track, key: SortKey): string | number {
  switch (key) {
    case 'title':
      return displayTitle(t).toLowerCase()
    case 'artist':
      return (t.artist ?? '').toLowerCase()
    case 'genre':
      return (t.genre ?? '').toLowerCase()
    case 'musical_key': {
      // Camelot sorts by number then letter: 1A, 1B, 2A ... 12B
      const k = t.mik?.key || t.musical_key || ''
      const m = /^(\d{1,2})([AB])$/.exec(k)
      return m ? Number(m[1]) * 2 + (m[2] === 'B' ? 1 : 0) : k ? 100 : 0
    }
    case 'energy':
      return t.mik?.energy ?? 0
    case 'club':
      return t.quality?.club ? 'ABCD'.indexOf(t.quality.club) + 1 : 0
    case 'source':
      return sourceLabel(t).toLowerCase()
    case 'crate':
      return crateSegments(t.crate).join('/')
    default:
      return t[key] ?? 0
  }
}

export default function App() {
  const [lib, setLib] = useState<Library | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [view, setView] = useState<View>('all')
  const [filter, setFilter] = useState<Filter>({ kind: 'none' })
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'artist', dir: 1 })
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [focusId, setFocusId] = useState<number | null>(null)
  const [playing, setPlaying] = useState<{ id: number; key: number } | null>(null)
  const [editing, setEditing] = useState<number | null>(null)
  const [kbSlug, setKbSlug] = useState<string | null>(null)
  const [sortingCrates, setSortingCrates] = useState<string | null>(null)
  const why = useIssueArticles()
  const openKb = useCallback((slug: string) => {
    setKbSlug(slug)
    setEditing(null)
    setView('kb')
  }, [])
  const [feed, setFeed] = useState<ActivityEvent[]>([])

  const load = useCallback(() => {
    api.library().then(setLib, (e) => setError(`Could not reach the library API: ${e.message}`))
  }, [])
  useEffect(load, [load])

  const onError = useCallback((msg: string) => setError(msg), [])
  useEffect(() => {
    if (!error) return
    const t = setTimeout(() => setError(null), 6000)
    return () => clearTimeout(t)
  }, [error])

  useEffect(() => {
    if (view === 'activity') api.feed().then(setFeed, (e) => setError(e.message))
  }, [view, lib])

  const tracks = useMemo(() => lib?.tracks ?? [], [lib])
  const byId = useMemo(() => new Map(tracks.map((t) => [t.id, t])), [tracks])

  // Tag vocabulary is derived locally so counts update instantly after tagging.
  const vocab = useMemo(() => {
    const v: Record<string, Map<string, number>> = {}
    for (const c of Object.keys(lib?.vocab ?? {})) v[c] = new Map()
    for (const t of tracks)
      for (const g of t.tags) {
        v[g.category] ??= new Map()
        v[g.category].set(g.tag, (v[g.category].get(g.tag) ?? 0) + 1)
      }
    return Object.fromEntries(
      Object.entries(v).map(([c, m]) => [
        c,
        [...m].map(([tag, count]) => ({ tag, count })).sort((a, b) => a.tag.localeCompare(b.tag)),
      ]),
    )
  }, [tracks, lib?.vocab])
  const categories = useMemo(() => Object.keys(lib?.vocab ?? {}), [lib?.vocab])

  // All Tracks = unique: lesser duplicates are hidden behind their kept copy.
  const unique = useMemo(
    () => tracks.filter((t) => t.kind !== 'acapella' && t.versions?.duplicate_of == null),
    [tracks],
  )
  const acapellas = useMemo(() => tracks.filter((t) => t.kind === 'acapella'), [tracks])

  const dupGroups = useMemo<Group[]>(
    () =>
      unique
        .filter((t) => t.versions?.duplicates.length)
        .map((k) => ({
          key: `d${k.id}`,
          title: `${k.artist ? k.artist + ' — ' : ''}${k.title ?? k.filename}`,
          keeperId: k.id,
          members: [k, ...(k.versions?.duplicates ?? []).map((i) => byId.get(i)).filter((x): x is Track => !!x)],
        }))
        .sort((a, b) => a.title.localeCompare(b.title)),
    [unique, byId],
  )
  const variantGroups = useMemo<Group[]>(() => {
    const songs = new Map<string, Track[]>()
    for (const t of unique)
      if (t.versions?.song_id && t.versions.variants.length) {
        const list = songs.get(t.versions.song_id) ?? []
        list.push(t)
        songs.set(t.versions.song_id, list)
      }
    return [...songs.entries()]
      .map(([key, members]) => {
        const first = members[0]
        const song = (key.split('|')[1] ?? '').replace(/\b\w/g, (c) => c.toUpperCase())
        return {
          key,
          title: key.startsWith('*|') ? `${song} (remixes by different artists)` : `${first.artist ?? ''} — ${song}`,
          keeperId: null,
          members: members.sort((a, b) => (a.duration ?? 0) - (b.duration ?? 0)),
        }
      })
      .sort((a, b) => a.title.localeCompare(b.title))
  }, [unique])

  const folders = useMemo(() => buildFolderTree(tracks), [tracks])
  const recentCutoff = Date.now() / 1000 - RECENT_DAYS * 86400
  const counts = useMemo(
    () => ({
      all: unique.length,
      duplicates: tracks.length - unique.length,
      variants: variantGroups.length,
      acapellas: acapellas.length,
      production: 0,
      recordings: 0,
      archive: 0,
      kb: 0,
      recent: unique.filter((t) => t.added_at >= recentCutoff).length,
      untagged: unique.filter((t) => !t.tags.length).length,
      activity: 0,
    }),
    [tracks, unique, acapellas, variantGroups, recentCutoff],
  )
  const gradeCounts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const t of unique) {
      const g = t.quality?.club ?? 'none'
      c[g] = (c[g] ?? 0) + 1
    }
    return c
  }, [tracks])
  const energyCounts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const t of unique) {
      const e = t.mik?.energy ?? 0
      const band = ENERGY_BANDS.find(([, lo, hi]) => e >= lo && e <= hi)
      if (band) c[band[0]] = (c[band[0]] ?? 0) + 1
    }
    return c
  }, [unique])
  const gridCounts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const t of unique) {
      const v = t.grid?.verdict ?? 'none'
      c[v] = (c[v] ?? 0) + 1
      if (t.grid?.edited) c.edited = (c.edited ?? 0) + 1
    }
    return c
  }, [unique])
  const crateTree = useMemo(() => buildCrateTree(unique), [unique])
  const crateCheck = useMemo(
    () => unique.filter((t) => t.crate && t.crate.source === 'auto' && t.crate.confidence < SURE).length,
    [unique],
  )
  const sortCrates = useCallback(async () => {
    try {
      setSortingCrates('Sorting… (measuring new tracks)')
      const j = await waitForJob(await cratesApi.sort(), undefined, 2000)
      if (j.status === 'error') throw new Error(j.error ?? 'sort failed')
      setSortingCrates(null)
      load()
    } catch (e) {
      setSortingCrates(null)
      onError(String(e))
    }
  }, [load, onError])
  const colorCounts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const t of tracks) if (t.color) c[t.color] = (c[t.color] ?? 0) + 1
    return c
  }, [unique])

  const visible = useMemo(() => {
    let list = view === 'acapellas' ? acapellas : filter.kind === 'folder' ? tracks : unique
    if (view === 'recent') list = list.filter((t) => t.added_at >= recentCutoff)
    if (view === 'untagged') list = list.filter((t) => !t.tags.length)
    if (filter.kind === 'folder') list = list.filter((t) => inFolder(t, filter.path))
    if (filter.kind === 'tag')
      list = list.filter((t) => t.tags.some((g) => g.category === filter.category && g.tag === filter.tag))
    if (filter.kind === 'color') list = list.filter((t) => t.color === filter.color)
    if (filter.kind === 'grade')
      list = list.filter((t) => (t.quality?.club ?? 'none') === filter.grade)
    if (filter.kind === 'grid')
      list = list.filter((t) =>
        filter.verdict === 'edited'
          ? t.grid?.edited
          : filter.verdict === 'none'
            ? !t.grid?.verdict
            : t.grid?.verdict === filter.verdict,
      )
    if (filter.kind === 'crate') list = list.filter((t) => inCrate(t, filter.path))
    if (filter.kind === 'crate_check')
      list = list.filter((t) => t.crate && t.crate.source === 'auto' && t.crate.confidence < SURE)
    if (filter.kind === 'energy')
      list = list.filter((t) => {
        const e = t.mik?.energy ?? 0
        return e >= filter.min && e <= filter.max
      })
    const q = query.trim().toLowerCase()
    if (q) {
      const words = q.split(/\s+/)
      list = list.filter((t) => {
        const hay = [t.title, t.artist, t.album, t.genre, t.filename, t.musical_key, t.year, ...t.tags.map((g) => g.tag)]
          .join(' ')
          .toLowerCase()
        return words.every((w) => hay.includes(w))
      })
    }
    const { key, dir } = sort
    return [...list].sort((a, b) => {
      const x = sortValue(a, key)
      const y = sortValue(b, key)
      if (x === y) return a.id - b.id
      // empty values always last
      if (x === '' || x === 0) return 1
      if (y === '' || y === 0) return -1
      return (x < y ? -1 : 1) * dir
    })
  }, [tracks, unique, acapellas, view, filter, query, sort, recentCutoff])

  const replace = useCallback((updated: Track[]) => {
    setLib((l) => {
      if (!l) return l
      const m = new Map(updated.map((t) => [t.id, t]))
      return {
        ...l,
        tracks: l.tracks.map((t) => {
          const u = m.get(t.id)
          return u ? { ...u, versions: u.versions ?? t.versions } : t
        }),
      }
    })
  }, [])
  const onChanged = useCallback((t: Track) => replace([t]), [replace])
  const keep = useCallback(
    (t: Track) => api.keep(t.id).then(setLib, (e) => onError(e.message)),
    [onError],
  )
  const searchGroups = (groups: Group[]) => {
    const q = query.trim().toLowerCase()
    if (!q) return groups
    return groups.filter((g) =>
      q.split(/\s+/).every((w) => (g.title + ' ' + g.members.map((t) => t.filename).join(' ')).toLowerCase().includes(w)),
    )
  }

  const play = useCallback((t: Track) => setPlaying((p) => ({ id: t.id, key: (p?.key ?? 0) + 1 })), [])
  const step = (delta: number) => {
    if (!visible.length) return
    const i = visible.findIndex((t) => t.id === playing?.id)
    const next = visible[(i + delta + visible.length) % visible.length]
    play(next)
  }

  // ↑/↓ move the focus, Enter plays it.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || view === 'activity' || view === 'production' || view === 'recordings' || view === 'kb' || view === 'archive' || editing != null) return
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Enter') return
      const i = visible.findIndex((t) => t.id === focusId)
      if (e.key === 'Enter') {
        if (i >= 0) play(visible[i])
        return
      }
      e.preventDefault()
      const next = visible[Math.min(visible.length - 1, Math.max(0, i + (e.key === 'ArrowDown' ? 1 : -1)))]
      if (next) {
        setSelected(new Set([next.id]))
        setFocusId(next.id)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [visible, focusId, view, play])

  const focus = focusId != null ? byId.get(focusId) ?? null : null
  const heading =
    filter.kind === 'folder'
      ? filter.path.split('/').pop()
      : filter.kind === 'tag'
        ? `${filter.category}: ${filter.tag}`
        : filter.kind === 'color'
          ? `Color: ${filter.color}`
          : filter.kind === 'grade'
            ? filter.grade === 'none'
              ? 'Not quality-checked yet'
              : `Club grade ${filter.grade}`
            : filter.kind === 'energy'
              ? filter.max === 0
                ? 'No Mixed In Key data yet'
                : `Energy ${filter.min}-${filter.max}`
              : filter.kind === 'crate'
                ? crateLabel(filter.path)
              : filter.kind === 'crate_check'
                ? 'Crate guesses to check'
              : filter.kind === 'grid'
                ? `Beatgrid: ${{ tight: 'tight', loose: 'loose', off_grid: 'off grid', edited: 'edited by you', none: 'not checked yet' }[filter.verdict]}`
          : {
                  all: 'All Tracks',
                  duplicates: 'Duplicates',
                  variants: 'Variants',
                  acapellas: 'Acapellas',
                  production: 'Production',
                  recordings: 'Recordings',
                  archive: 'Archive',
                  kb: 'Knowledge book',
                  recent: 'Recently Added',
                  untagged: 'Untagged',
                  activity: 'Activity',
                }[view]

  if (!lib)
    return (
      <div className="loading">
        {error ? (
          <>
            <p>{error}</p>
            <p className="muted">
              Start it with <code>djpipe serve</code>, then reload.
            </p>
          </>
        ) : (
          <p className="muted">Loading library…</p>
        )}
      </div>
    )

  return (
    <div className="app">
      <Sidebar
        view={view}
        filter={filter}
        counts={counts}
        vocab={vocab}
        colors={lib.colors}
        colorCounts={colorCounts}
        gradeCounts={gradeCounts}
        energyCounts={energyCounts}
        gridCounts={gridCounts}
        mik={lib.features.mik}
        folders={folders}
        crates={crateTree}
        crateCheck={crateCheck}
        onSortCrates={sortCrates}
        sortingCrates={sortingCrates}
        onView={setView}
        onFilter={setFilter}
      />

      <main className="main">
        <header className="toolbar">
          <div>
            <h1>{heading}</h1>
            <div className="muted small">
              {view === 'activity'
                ? `${feed.length} recent events`
                : view === 'duplicates'
                  ? `${dupGroups.length} songs with ${counts.duplicates} extra copies, hidden from All Tracks`
                  : view === 'variants'
                    ? `${variantGroups.length} songs you have in more than one version`
                    : view === 'production'
                      ? 'Projects, samples and notes for producing'
                      : view === 'recordings'
                        ? 'Your voice memos: ideas, singing, acoustic takes'
                    : `${visible.length} of ${unique.length} unique tracks` +
                      (filter.kind === 'folder' ? ' (folder view includes duplicates)' : '')}
              {filter.kind === 'folder' && <span className="crumb"> · {filter.path}</span>}
            </div>
          </div>
          {view !== 'activity' && (
            <input
              className="search"
              type="search"
              placeholder="Search title, artist, genre, tag…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          )}
        </header>

        {selected.size > 1 && (
          <BulkBar
            ids={[...selected]}
            categories={categories}
            onDone={(ts) => replace(ts)}
            onError={onError}
            onClear={() => setSelected(new Set())}
          />
        )}

        {view === 'activity' ? (
          <div className="feed">
            <Timeline
              events={feed}
              onOpen={(id) => {
                setView('all')
                setFilter({ kind: 'none' })
                setSelected(new Set([id]))
                setFocusId(id)
              }}
            />
          </div>
        ) : view === 'kb' ? (
          <KnowledgeBase slug={kbSlug} onOpen={setKbSlug} onError={onError} />
        ) : view === 'archive' ? (
          <ArchiveView onChanged={load} onError={onError} onOpenKb={openKb} />
        ) : editing != null && byId.get(editing) ? (
          <GridEditor
            key={editing}
            track={byId.get(editing)!}
            onClose={() => setEditing(null)}
            onChanged={load}
            onError={onError}
            onOpenKb={openKb}
          />
        ) : view === 'production' ? (
          <ProductionView query={query} onError={onError} />
        ) : view === 'recordings' ? (
          <RecordingsView query={query} onError={onError} onOpenKb={openKb} />
        ) : view === 'duplicates' || view === 'variants' ? (
          <GroupList
            mode={view}
            groups={searchGroups(view === 'duplicates' ? dupGroups : variantGroups)}
            playingId={playing?.id ?? null}
            selectedId={focusId}
            onPlay={play}
            onSelect={(t) => {
              setSelected(new Set([t.id]))
              setFocusId(t.id)
            }}
            onKeep={keep}
          />
        ) : (
          <TrackTable
            tracks={visible}
            selected={selected}
            focusId={focusId}
            playingId={playing?.id ?? null}
            sort={sort}
            onSort={(key) => setSort((s) => ({ key, dir: s.key === key ? (-s.dir as 1 | -1) : 1 }))}
            onSelect={(ids, id) => {
              setSelected(ids)
              setFocusId(id)
            }}
            onPlay={play}
            onRate={(t, rating) => api.patch(t.id, { rating }).then(onChanged, (e) => onError(e.message))}
            mik={lib.features.mik}
          />
        )}
      </main>

      {focus ? (
        <DetailPanel
          key={focus.id}
          track={focus}
          colors={lib.colors}
          categories={categories}
          vocab={vocab}
          onChanged={onChanged}
          onError={onError}
          onPlay={play}
          related={(ids) => ids.map((i) => byId.get(i)).filter((x): x is Track => !!x)}
          onOpen={(t) => {
            setSelected(new Set([t.id]))
            setFocusId(t.id)
          }}
          onKeep={keep}
          onEdit={(t) => {
            setEditing(t.id)
            if (view === 'kb' || view === 'archive') setView('all')
          }}
          onOpenKb={openKb}
          why={why}
          mik={lib.features.mik}
        />
      ) : (
        <aside className="detail empty-detail">
          <p className="muted">Select a track to tag it and see where it came from.</p>
          <p className="muted small">
            ↑/↓ to move · Enter or double-click to play · Space play/pause · ⌘/Shift-click to
            select many and tag them together
          </p>
        </aside>
      )}

      <Player track={playing ? byId.get(playing.id) ?? null : null} playKey={playing?.key ?? 0} onNext={() => step(1)} onPrev={() => step(-1)} />

      {error && (
        <div className="toast" onClick={() => setError(null)}>
          {error}
        </div>
      )}
    </div>
  )
}

function BulkBar(props: {
  ids: number[]
  categories: string[]
  onDone: (t: Track[]) => void
  onError: (m: string) => void
  onClear: () => void
}) {
  const [category, setCategory] = useState(props.categories[0] ?? 'Vibe')
  const [tag, setTag] = useState('')
  const go = async (action: 'add' | 'remove') => {
    if (!tag.trim()) return
    try {
      const r = await api.bulkTag(props.ids, category, tag.trim(), action)
      props.onDone(r.tracks)
      setTag('')
    } catch (e) {
      props.onError(e instanceof Error ? e.message : String(e))
    }
  }
  return (
    <div className="bulkbar">
      <strong>{props.ids.length} selected</strong>
      <select value={category} onChange={(e) => setCategory(e.target.value)}>
        {props.categories.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
      <input
        placeholder="tag"
        value={tag}
        onChange={(e) => setTag(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && go('add')}
      />
      <button className="primary" onClick={() => go('add')}>
        Add tag
      </button>
      <button onClick={() => go('remove')}>Remove</button>
      <button className="link" onClick={props.onClear}>
        Clear selection
      </button>
    </div>
  )
}
