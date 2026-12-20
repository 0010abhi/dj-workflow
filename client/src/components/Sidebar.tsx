import { useState } from 'react'
import type { FolderNode } from '../lib/tree'
import { COLOR_HEX } from '../lib/format'

export type View = 'all' | 'duplicates' | 'variants' | 'acapellas' | 'production' | 'recordings' | 'archive' | 'kb' | 'recent' | 'untagged' | 'activity'
export type Filter =
  | { kind: 'none' }
  | { kind: 'folder'; path: string }
  | { kind: 'tag'; category: string; tag: string }
  | { kind: 'color'; color: string }
  | { kind: 'grade'; grade: string }
  | { kind: 'energy'; min: number; max: number }
  | { kind: 'grid'; verdict: string }
  | { kind: 'crate'; path: string }
  | { kind: 'crate_check' }

interface Props {
  view: View
  filter: Filter
  counts: Record<View, number>
  vocab: Record<string, { tag: string; count: number }[]>
  colors: string[]
  colorCounts: Record<string, number>
  gradeCounts: Record<string, number>
  energyCounts: Record<string, number>
  gridCounts: Record<string, number>
  mik: boolean
  folders: FolderNode[]
  crates: FolderNode[]
  crateCheck: number
  onSortCrates: () => void
  sortingCrates: string | null
  onView: (v: View) => void
  onFilter: (f: Filter) => void
}

export const GRID_FILTERS: [string, string][] = [
  ['tight', 'Tight'],
  ['loose', 'Loose'],
  ['off_grid', 'Off grid'],
  ['edited', 'Edited by you'],
  ['none', 'Not checked yet'],
]

const GRADE_NAMES: Record<string, string> = {
  A: 'Club-ready',
  B: 'Good',
  C: 'Use with care',
  D: 'Replace',
  none: 'Not checked yet',
}

export const ENERGY_BANDS: [label: string, min: number, max: number][] = [
  ['Warm-up · 1-4', 1, 4],
  ['Build · 5-6', 5, 6],
  ['Peak · 7-10', 7, 10],
  ['No MIK yet', 0, 0],
]

const VIEWS: { id: View; label: string; icon: string }[] = [
  { id: 'all', label: 'All Tracks', icon: '♫' },
  { id: 'duplicates', label: 'Duplicates', icon: '⧉' },
  { id: 'variants', label: 'Variants', icon: '⑂' },
  { id: 'acapellas', label: 'Acapellas', icon: '🎤' },
  { id: 'production', label: 'Production', icon: '◆' },
  { id: 'recordings', label: 'Recordings', icon: '🎙' },
  { id: 'archive', label: 'Archive', icon: '🗄' },
  { id: 'recent', label: 'Recently Added', icon: '◷' },
  { id: 'untagged', label: 'Untagged', icon: '◌' },
  { id: 'activity', label: 'Activity', icon: '≋' },
]

export function Sidebar(p: Props) {
  const isTag = (c: string, t: string) =>
    p.filter.kind === 'tag' && p.filter.category === c && p.filter.tag === t
  const tagCategories = Object.entries(p.vocab).filter(([, tags]) => tags.length)

  return (
    <nav className="sidebar">
      <div className="brand">
        <span className="brand-mark">◉</span> djpipe
        <button
          className={`kb-open ${p.view === 'kb' ? 'active' : ''}`}
          title="Knowledge book: how this works, curating and correcting music"
          onClick={() => p.onView('kb')}
        >
          📖
        </button>
      </div>

      <Section title="Library">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            className={`nav-item ${p.view === v.id && p.filter.kind === 'none' ? 'active' : ''}`}
            onClick={() => {
              p.onView(v.id)
              p.onFilter({ kind: 'none' })
            }}
          >
            <span className="nav-icon">{v.icon}</span>
            <span className="nav-label">{v.label}</span>
            {!['activity', 'production', 'recordings', 'archive', 'kb'].includes(v.id) && <span className="nav-count">{p.counts[v.id]}</span>}
          </button>
        ))}
      </Section>

      <Section title="Crates (for sets)">
        <div className="tree crate-tree">
          {p.crates.map((n) => (
            <TreeNode
              key={n.path}
              node={n}
              depth={0}
              startClosed
              selected={p.filter.kind === 'crate' ? p.filter.path : null}
              onSelect={(path) => {
                p.onView('all')
                p.onFilter({ kind: 'crate', path })
              }}
            />
          ))}
        </div>
        <button
          className={`nav-item small ${p.filter.kind === 'crate_check' ? 'active' : ''}`}
          title="The sorter was guessing on these: a quick listen and one click each"
          onClick={() => {
            p.onView('all')
            p.onFilter({ kind: 'crate_check' })
          }}
        >
          <span className="nav-icon">✋</span>
          <span className="nav-label">Guesses to check</span>
          <span className="nav-count">{p.crateCheck}</span>
        </button>
        <button className="nav-item small" disabled={!!p.sortingCrates} onClick={p.onSortCrates}
          title="Measure new tracks' sound, then sort again. Crates you set yourself never change.">
          <span className="nav-icon">↻</span>
          <span className="nav-label">{p.sortingCrates ?? 'Sort again'}</span>
        </button>
      </Section>

      <Section title="Quality (club)">
        {(['A', 'B', 'C', 'D', 'none'] as const).map((g) => (
          <button
            key={g}
            className={`nav-item small ${p.filter.kind === 'grade' && p.filter.grade === g ? 'active' : ''}`}
            onClick={() => {
              p.onView('all')
              p.onFilter({ kind: 'grade', grade: g })
            }}
          >
            <span className={`grade g${g} sm`}>{g === 'none' ? '–' : g}</span>
            <span className="nav-label">{GRADE_NAMES[g]}</span>
            <span className="nav-count">{p.gradeCounts[g] ?? 0}</span>
          </button>
        ))}
      </Section>

      <Section title="Beatgrid">
        {GRID_FILTERS.map(([v, label]) => (
          <button
            key={v}
            className={`nav-item small ${p.filter.kind === 'grid' && p.filter.verdict === v ? 'active' : ''}`}
            onClick={() => {
              p.onView('all')
              p.onFilter({ kind: 'grid', verdict: v })
            }}
          >
            <span className="nav-icon">📏</span>
            <span className="nav-label">{label}</span>
            <span className="nav-count">{p.gridCounts[v] ?? 0}</span>
          </button>
        ))}
      </Section>

      {p.mik && <Section title="Energy (Mixed In Key)">
        {ENERGY_BANDS.map(([label, min, max]) => (
          <button
            key={label}
            className={`nav-item small ${p.filter.kind === 'energy' && p.filter.min === min ? 'active' : ''}`}
            onClick={() => {
              p.onView('all')
              p.onFilter({ kind: 'energy', min, max })
            }}
          >
            <span className="nav-icon">⚡</span>
            <span className="nav-label">{label}</span>
            <span className="nav-count">{p.energyCounts[label] ?? 0}</span>
          </button>
        ))}
      </Section>}

      <Section title="Colors">
        <div className="color-row">
          {p.colors.map((c) => (
            <button
              key={c}
              title={`${c} (${p.colorCounts[c] ?? 0})`}
              className={`color-dot ${p.filter.kind === 'color' && p.filter.color === c ? 'active' : ''}`}
              style={{ background: COLOR_HEX[c] }}
              onClick={() => {
                p.onView('all')
                p.onFilter({ kind: 'color', color: c })
              }}
            />
          ))}
        </div>
      </Section>

      <Section title="My Tags">
        {tagCategories.length === 0 && (
          <p className="hint">Tag tracks in the panel on the right; tags show up here.</p>
        )}
        {tagCategories.map(([cat, tags]) => (
          <div key={cat} className="tag-group">
            <div className="tag-group-title">{cat}</div>
            {tags.map((t) => (
              <button
                key={t.tag}
                className={`nav-item small ${isTag(cat, t.tag) ? 'active' : ''}`}
                onClick={() => {
                  p.onView('all')
                  p.onFilter({ kind: 'tag', category: cat, tag: t.tag })
                }}
              >
                <span className="nav-icon">#</span>
                <span className="nav-label">{t.tag}</span>
                <span className="nav-count">{t.count}</span>
              </button>
            ))}
          </div>
        ))}
      </Section>

      <Section title="Source Folders" grow>
        <div className="tree">
          {p.folders.map((n) => (
            <TreeNode
              key={n.path}
              node={n}
              depth={0}
              selected={p.filter.kind === 'folder' ? p.filter.path : null}
              onSelect={(path) => {
                p.onView('all')
                p.onFilter({ kind: 'folder', path })
              }}
            />
          ))}
        </div>
      </Section>
    </nav>
  )
}

function Section(props: { title: string; grow?: boolean; children: React.ReactNode }) {
  return (
    <section className={`side-section ${props.grow ? 'grow' : ''}`}>
      <h3>{props.title}</h3>
      {props.children}
    </section>
  )
}

function TreeNode(props: {
  node: FolderNode
  depth: number
  selected: string | null
  startClosed?: boolean
  onSelect: (path: string) => void
}) {
  const { node, depth, selected } = props
  const onPath = selected != null && (selected === node.path || selected.startsWith(node.path + '/'))
  const [open, setOpen] = useState((depth === 0 && !props.startClosed) || onPath)
  const hasKids = node.children.length > 0
  return (
    <div>
      <div
        className={`tree-row ${selected === node.path ? 'active' : ''}`}
        style={{ paddingLeft: 8 + depth * 12 }}
        onClick={() => props.onSelect(node.path)}
        title={node.path}
      >
        <span
          className={`tree-caret ${hasKids ? '' : 'leaf'}`}
          onClick={(e) => {
            e.stopPropagation()
            setOpen(!open)
          }}
        >
          {hasKids ? (open ? '▾' : '▸') : '·'}
        </span>
        <span className="tree-name">{node.name.trim() || '(unnamed)'}</span>
        <span className="nav-count">{node.count}</span>
      </div>
      {open &&
        node.children.map((c) => (
          <TreeNode key={c.path} {...props} node={c} depth={depth + 1} />
        ))}
    </div>
  )
}
