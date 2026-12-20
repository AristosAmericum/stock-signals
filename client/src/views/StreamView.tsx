import { useEffect, useState } from 'react'
import { api, type Post, type PostAuthor } from '../lib/api'
import PostCard from '../components/PostCard'

// Twitter-style stream of members' Bluesky posts, served from member_posts in
// reference.sqlite. Only members hand-seeded in dataset.network.bluesky_handles
// are covered — run `python -m src.dataset.build --source bluesky --merge`.
const PAGE = 25

export default function StreamView() {
  const [posts, setPosts] = useState<Post[]>([])
  const [total, setTotal] = useState(0)
  const [authors, setAuthors] = useState<PostAuthor[]>([])
  const [who, setWho] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => { api.postAuthors().then((r) => setAuthors(r.authors)).catch(() => {}) }, [])

  const load = (offset: number, reset: boolean) => {
    setLoading(true)
    api.posts({ limit: PAGE, offset, bioguide: who })
      .then((r) => { setPosts(reset ? r.posts : [...posts, ...r.posts]); setTotal(r.total) })
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => setLoading(false))
  }
  useEffect(() => { load(0, true) }, [who])  // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="card" style={{ marginTop: 16 }}><div className="empty">stream unavailable — {err}</div></div>

  return (
    <div style={{ maxWidth: 640, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="card" style={{ padding: '10px 14px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <h2 style={{ margin: 0 }}>Stream</h2>
        <span className="hint">bluesky · member_posts</span>
        <select value={who} onChange={(e) => setWho(e.target.value)} style={{ marginLeft: 'auto' }}>
          <option value="">all members</option>
          {authors.map((a) => (
            <option key={a.bioguide_id} value={a.bioguide_id}>
              {a.full_name} ({a.post_count})
            </option>
          ))}
        </select>
      </div>

      {posts.map((p) => <PostCard key={`${p.bioguide_id}:${p.uri}:${p.is_repost}`} post={p} />)}

      {posts.length === 0 && !loading &&
        <div className="card"><div className="empty">
          no posts — seed dataset.network.bluesky_handles (hand-verify each account!)
          then run: python -m src.dataset.build --source bluesky --merge
        </div></div>}

      {posts.length < total &&
        <button className="btn" disabled={loading} onClick={() => load(posts.length, false)}>
          {loading ? 'loading…' : `load more (${posts.length}/${total})`}
        </button>}
    </div>
  )
}
