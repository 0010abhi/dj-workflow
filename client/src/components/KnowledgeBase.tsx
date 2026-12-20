import { marked } from 'marked'
import { useEffect, useMemo, useState } from 'react'
import { kbApi, type KbArticle } from '../api/client'

/** The knowledge book: how this pipeline works and the nuances of curating and correcting
 *  music. Articles ship with the app (djpipe/kb/*.md); the AI layer reads the same ones. */
export function KnowledgeBase(props: { slug: string | null; onOpen: (slug: string) => void; onError: (m: string) => void }) {
  const { slug, onOpen, onError } = props
  const [list, setList] = useState<KbArticle[]>([])
  const [article, setArticle] = useState<KbArticle | null>(null)
  useEffect(() => {
    kbApi.list().then(setList, (e) => onError(e.message))
  }, [onError])
  useEffect(() => {
    const s = slug ?? list[0]?.slug
    if (!s) return
    kbApi.get(s).then(setArticle, (e) => onError(e.message))
  }, [slug, list, onError])

  const html = useMemo(() => (article?.body ? (marked.parse(article.body, { async: false }) as string) : ''), [article])
  const current = slug ?? list[0]?.slug
  return (
    <div className="kb">
      <nav className="kb-nav">
        <div className="kb-nav-title">📖 Knowledge book</div>
        {list.map((a) => (
          <button key={a.slug} className={`kb-link ${a.slug === current ? 'active' : ''}`} onClick={() => onOpen(a.slug)}>
            <span>{a.icon}</span>
            <span>
              <span className="kb-link-title">{a.title}</span>
              <span className="muted small">{a.summary}</span>
            </span>
          </button>
        ))}
      </nav>
      <article className="kb-article">
        {/* Articles are this project's own markdown files, not user or web content. */}
        <div dangerouslySetInnerHTML={{ __html: html }} />
      </article>
    </div>
  )
}

/** Which article explains a quality issue code (from the articles' `issues:` front matter). */
export function useIssueArticles(): Record<string, string> {
  const [map, setMap] = useState<Record<string, string>>({})
  useEffect(() => {
    kbApi
      .list()
      .then((arts) => setMap(Object.fromEntries(arts.flatMap((a) => a.issues.map((c) => [c, a.slug])))))
      .catch(() => {})
  }, [])
  return map
}
