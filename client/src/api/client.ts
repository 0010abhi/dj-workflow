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

export type Recording = components['schemas']['Recording']
export type RecordingPatch = components['schemas']['RecordingPatch']
export type RecCopy = components['schemas']['RecCopy']
export const recordingsApi = {
  list: () => req<Recording[]>('/api/recordings'),
  patch: (id: number, body: RecordingPatch) =>
    req<Recording>(`/api/recordings/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  copies: (id: number) => req<RecCopy[]>(`/api/recordings/${id}/copies`),
  import: () => req<Job>('/api/recordings/import', { method: 'POST', body: JSON.stringify({ analyse: true }) }),
  audioUrl: (id: number) => `/api/recordings/${id}/audio`,
}

export type Job = components['schemas']['Job']
export type GridState = components['schemas']['GridState']
export type FixIn = components['schemas']['FixIn']
export type ArchiveEntry = components['schemas']['ArchiveEntry']
export type KbArticle = components['schemas']['KbArticle']
export type GridSummary = components['schemas']['GridSummary']

const post = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const gridApi = {
  get: (id: number) => req<GridState>(`/api/tracks/${id}/grid`),
  analyse: (id: number) => req<Job>(`/api/tracks/${id}/grid/analyse`, { method: 'POST' }),
  save: (id: number, bpm: number, downbeat_s: number) =>
    req<GridState>(`/api/tracks/${id}/grid`, { ...post({ bpm, downbeat_s }), method: 'PUT' }),
  reset: (id: number) => req<GridState>(`/api/tracks/${id}/grid`, { method: 'DELETE' }),
}

export const fixApi = {
  plan: (id: number, body: FixIn) => req<Record<string, any>>(`/api/tracks/${id}/fix/plan`, post(body)),
  preview: (id: number, body: FixIn) => req<Job>(`/api/tracks/${id}/fix/preview`, post(body)),
  apply: (id: number, body: FixIn) => req<Job>(`/api/tracks/${id}/fix`, post(body)),
  job: (id: number) => req<Job>(`/api/jobs/${id}`),
  fileUrl: (jobId: number, name: string) => `/api/jobs/${jobId}/files/${encodeURIComponent(name)}`,
}

/** Poll a job until it finishes. */
export async function waitForJob(job: Job, onTick?: (j: Job) => void, everyMs = 800): Promise<Job> {
  let j = job
  while (j.status === 'queued' || j.status === 'running') {
    await new Promise((r) => setTimeout(r, everyMs))
    j = await fixApi.job(j.id)
    onTick?.(j)
  }
  return j
}

export const archiveApi = {
  list: () => req<ArchiveEntry[]>('/api/archive'),
  restore: (id: number) => req<Job>(`/api/archive/${id}/restore`, { method: 'POST' }),
  remove: (id: number) => req<ArchiveEntry>(`/api/archive/${id}?confirm=true`, { method: 'DELETE' }),
}

export const kbApi = {
  list: () => req<KbArticle[]>('/api/kb'),
  get: (slug: string) => req<KbArticle>(`/api/kb/${slug}`),
}

export type Crate = components['schemas']['Crate']
export type CrateIn = components['schemas']['CrateIn']
export const cratesApi = {
  set: (id: number, body: CrateIn) => req<Track>(`/api/tracks/${id}/crate`, { ...post(body), method: 'PUT' }),
  clear: (id: number) => req<Track>(`/api/tracks/${id}/crate`, { method: 'DELETE' }),
  sort: () => req<Job>('/api/crates/sort', { method: 'POST' }),
}
