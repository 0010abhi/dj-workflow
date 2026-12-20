import type { Track } from '../api/client'

export function duration(s?: number | null): string {
  if (!s || !isFinite(s)) return ''
  const m = Math.floor(s / 60)
  return `${m}:${String(Math.floor(s % 60)).padStart(2, '0')}`
}

export function when(ts: number): string {
  const d = new Date(ts * 1000)
  const days = Math.floor((Date.now() - d.getTime()) / 86_400_000)
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  if (days < 1 && d.getDate() === new Date().getDate()) return `Today ${time}`
  if (days < 2) return `Yesterday ${time}`
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })
}

export function displayTitle(t: Track): string {
  return t.title || t.filename
}

/** Stable hue per track, for the generated cover art. */
export function hue(seed: string): number {
  let h = 0
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0
  return h % 360
}

export function initials(t: Track): string {
  const src = t.artist || t.title || t.filename
  return src
    .split(/[\s&,]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('')
}

/** "dj-music/DJ /Collection/HOUSE" -> "HOUSE  ·  dj-music" (short label for the table) */
export function sourceLabel(t: Track): string {
  const o = t.origins.find((x) => x.status === 'copied') ?? t.origins[0]
  if (!o) return ''
  const parts = o.folder.split('/')
  return parts.length > 1 ? `${parts[parts.length - 1].trim()} · ${parts[0]}` : parts[0]
}

export const COLOR_HEX: Record<string, string> = {
  pink: '#ff6ec7',
  red: '#ff4d5e',
  orange: '#ff9f1a',
  yellow: '#ffd60a',
  green: '#3ddc84',
  aqua: '#22d3ee',
  blue: '#4d7cff',
  purple: '#a66bff',
}

export const GRADE_LABEL: Record<string, string> = {
  A: 'Club-ready',
  B: 'Good',
  C: 'Use with care',
  D: 'Replace',
}

/** Camelot key: from Mixed In Key when available, else the file's key tag. */
export function camelot(t: Track): string {
  return t.mik?.key || t.musical_key || ''
}

export function mmss(s: number): string {
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
}
