// Typed client for the library API. Types come from the FastAPI models (src/djpipe/api/schemas.py)
// via `npm run gen:api`, so a backend change that breaks the app fails `npm run build`.
import type { components } from './schema'

export type Track = components['schemas']['Track']
export type Library = components['schemas']['Library']
export type ActivityEvent = components['schemas']['Event']
export type TrackPatch = components['schemas']['TrackPatch']
export type Tag = components['schemas']['Tag']
export type Color = NonNullable<Track['color']>

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const detail = body?.detail
    const msg = Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : detail
    throw new Error(msg || `${res.status} ${res.statusText}`)
  }
  return res.json() as Promise<T>
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
})

export const api = {
  library: () => req<Library>('/api/library'),
  sync: () => req<{ added: number }>('/api/sync', { method: 'POST' }),
  patch: (id: number, body: TrackPatch) => req<Track>(`/api/tracks/${id}`, json('PATCH', body)),
  addTag: (id: number, category: string, tag: string) =>
    req<Track>(`/api/tracks/${id}/tags`, json('POST', { category, tag })),
  removeTag: (id: number, category: string, tag: string) =>
    req<Track>(`/api/tracks/${id}/tags?${new URLSearchParams({ category, tag })}`, {
      method: 'DELETE',
    }),
  bulkTag: (trackIds: number[], category: string, tag: string, action: 'add' | 'remove') =>
    req<{ tracks: Track[] }>(
      '/api/tags/bulk',
      json('POST', { track_ids: trackIds, category, tag, action }),
    ),
  mikImport: () => req<components['schemas']['MikImportResult']>('/api/mik/import', { method: 'POST' }),
  keep: (id: number) => req<Library>(`/api/tracks/${id}/keep`, { method: 'POST' }),
  trackEvents: (id: number) => req<ActivityEvent[]>(`/api/tracks/${id}/events`),
  feed: (limit = 300) => req<ActivityEvent[]>(`/api/events?limit=${limit}`),
  audioUrl: (id: number) => `/api/tracks/${id}/audio`,
}

export type Quality = components['schemas']['Quality']
export type QualityIssue = components['schemas']['QualityIssue']
export type Mik = components['schemas']['Mik']
export type Grade = NonNullable<Quality['club']>
export type Versions = components['schemas']['Versions']
export type ProductionItem = components['schemas']['ProductionItem']
export const productionApi = {
  items: () => req<ProductionItem[]>('/api/production'),
  audioUrl: (path: string) => `/api/production/audio?path=${encodeURIComponent(path)}`,
}
