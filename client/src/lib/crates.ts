// Crates: where a track sits in your sets. Mirrors src/djpipe/library/categories.py.
import type { Track } from '../api/client'
import type { FolderNode } from './tree'

export type Crate = NonNullable<Track['crate']>
export type Family = Crate['family']

export const FAMILIES: [Family, string, string][] = [
  ['club_pop', 'Club Pop', '🎤'],
  ['house', 'House', '🏠'],
  ['techno', 'Techno', '⚙'],
  ['trance', 'Trance', '🌀'],
  ['other', 'Other', '◇'],
  ['unsorted', 'Unsorted', '?'],
]
export const FAMILY_LABEL = Object.fromEntries(FAMILIES.map(([k, l]) => [k, l])) as Record<Family, string>

export const SLOTS: Record<string, string> = {
  sundowner: 'Sundowner',
  early_night: 'Early Night',
  peak_time: 'Peak Time',
}
export const LANGUAGES: Record<string, string> = {
  bollywood: 'Bollywood',
  hindi: 'Hindi',
  punjabi: 'Punjabi',
  english: 'English',
}
export const VERSIONS: Record<string, string> = { remix: 'Remixes', original: 'Originals' }

/** style id -> [label, slot it belongs to] */
export const STYLES: Record<string, Record<string, [string, string | null]>> = {
  house: {
    organic: ['Organic House', 'sundowner'],
    chill: ['Chill House', 'sundowner'],
    deep: ['Deep House', 'sundowner'],
    melodic: ['Melodic House', 'early_night'],
    progressive: ['Progressive House', 'early_night'],
    tech: ['Tech House', 'early_night'],
    electro: ['Electro House', 'early_night'],
    big_room: ['Big Room', 'early_night'],
    future: ['Future House', 'early_night'],
  },
  techno: { melodic: ['Melodic Techno', null], techno: ['Techno', null] },
  trance: { shiva: ['Shiva Trance', null], psytrance: ['Psytrance', null], trance: ['Trance', null] },
  other: {
    hip_hop: ['Hip Hop / R&B', null],
    bass: ['Bass (Dubstep / Trap / D&B)', null],
    rock: ['Rock', null],
    downtempo: ['Downtempo / Chill', null],
    spiritual: ['Mantra / Devotional', null],
    other: ['Other', null],
  },
}
export const FAMILY_SLOTS: Record<string, string[]> = {
  house: ['sundowner', 'early_night'],
  techno: ['early_night', 'peak_time'],
}

/** Under this, the sorter was guessing: worth a look. */
export const SURE = 0.5

/** Path segments of a crate, as used by the sidebar tree and the crate filter. */
export function crateSegments(c: Crate | null | undefined): string[] {
  if (!c) return ['unsorted']
  switch (c.family) {
    case 'club_pop':
      return ['club_pop', c.language ?? 'unknown', c.version ?? 'original']
    case 'house':
      return ['house', c.slot ?? 'unknown', c.style ?? 'unknown']
    case 'techno':
      return ['techno', c.slot ?? 'early_night']
    case 'trance':
    case 'other':
      return [c.family, c.style ?? (c.family === 'trance' ? 'trance' : 'other')]
    default:
      return ['unsorted']
  }
}

export function inCrate(t: Track, path: string): boolean {
  const p = crateSegments(t.crate).join('/')
  return p === path || p.startsWith(path + '/')
}

function segLabel(seg: string, i: number, fam: string): string {
  if (i === 0) return FAMILY_LABEL[seg as Family] ?? seg
  if (seg === 'unknown') return fam === 'club_pop' ? 'Language?' : 'Not sure yet'
  if (fam === 'club_pop') return i === 1 ? LANGUAGES[seg] : VERSIONS[seg]
  if (fam === 'house' || fam === 'techno') return i === 1 ? SLOTS[seg] : STYLES[fam]?.[seg]?.[0] ?? seg
  return STYLES[fam]?.[seg]?.[0] ?? seg
}

export function crateLabel(path: string): string {
  const segs = path.split('/')
  return segs.map((s, i) => segLabel(s, i, segs[0])).join(' › ')
}

/** Short label for the track table. */
export function crateShort(c: Crate | null | undefined): string {
  if (!c || c.family === 'unsorted') return ''
  if (c.family === 'club_pop')
    return `${c.language ? LANGUAGES[c.language] : '?'} ${c.version === 'remix' ? 'Remix' : 'Orig'}`
  if (c.family === 'house') return c.style ? STYLES.house[c.style]?.[0] ?? 'House' : `House · ${SLOTS[c.slot ?? ''] ?? ''}`
  if (c.family === 'techno') return `Techno · ${c.slot === 'peak_time' ? 'Peak' : 'Early'}`
  return c.style_label ?? FAMILY_LABEL[c.family]
}

// sidebar tree, in a fixed musical order rather than alphabetical
const ORDER: Record<string, string[]> = {
  club_pop: ['bollywood', 'hindi', 'punjabi', 'english', 'unknown'],
  house: ['sundowner', 'early_night', 'unknown'],
  techno: ['early_night', 'peak_time'],
}
function rank(parent: string, seg: string): number {
  const fam = parent.split('/')[0]
  const lists = [
    FAMILIES.map(([k]) => k as string),
    ORDER[parent] ?? [],
    ['remix', 'original'],
    Object.keys(STYLES[fam] ?? {}),
  ]
  for (const l of lists) {
    const i = l.indexOf(seg)
    if (i >= 0) return i
  }
  return 99
}

export function buildCrateTree(tracks: Track[]): FolderNode[] {
  const root: FolderNode = { name: '', path: '', count: 0, children: [] }
  for (const t of tracks) {
    const segs = crateSegments(t.crate)
    let node = root
    segs.forEach((seg, i) => {
      const path = segs.slice(0, i + 1).join('/')
      let child = node.children.find((c) => c.path === path)
      if (!child) {
        child = { name: segLabel(seg, i, segs[0]), path, count: 0, children: [] }
        node.children.push(child)
      }
      child.count++
      node = child
    })
  }
  const sort = (n: FolderNode) => {
    n.children.sort((a, b) => rank(n.path, a.path.split('/').pop()!) - rank(n.path, b.path.split('/').pop()!))
    n.children.forEach(sort)
  }
  sort(root)
  return root.children
}
