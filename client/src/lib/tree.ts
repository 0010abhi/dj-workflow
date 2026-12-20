import type { Track } from '../api/client'

export interface FolderNode {
  name: string
  path: string
  count: number
  children: FolderNode[]
}

interface Building {
  name: string
  path: string
  ids: Set<number>
  children: Map<string, Building>
}

/** Folder tree of where tracks came from. A track counts once per folder even if several of its
 *  copies (duplicates) lived under it. */
export function buildFolderTree(tracks: Track[]): FolderNode[] {
  const root = new Map<string, Building>()
  for (const t of tracks) {
    for (const o of t.origins) {
      let level = root
      let path = ''
      for (const seg of o.folder.split('/')) {
        path = path ? `${path}/${seg}` : seg
        let node = level.get(seg)
        if (!node) {
          node = { name: seg, path, ids: new Set(), children: new Map() }
          level.set(seg, node)
        }
        node.ids.add(t.id)
        level = node.children
      }
    }
  }
  const finish = (m: Map<string, Building>): FolderNode[] =>
    [...m.values()]
      .map((b) => ({ name: b.name, path: b.path, count: b.ids.size, children: finish(b.children) }))
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }))
  return finish(root)
}

export function inFolder(t: Track, folder: string): boolean {
  return t.origins.some((o) => o.folder === folder || o.folder.startsWith(folder + '/'))
}
