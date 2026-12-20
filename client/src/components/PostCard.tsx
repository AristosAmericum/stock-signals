import { type Post } from '../lib/api'
import { relTime } from '../lib/thermal'

// One post in the twitter-style stream: member identity + relative time up top,
// repost attribution when the member surfaced someone else's post, then the
// text and a mono engagement footer.
export default function PostCard({ post }: { post: Post }) {
  const counts: [string, number | null][] = [
    ['replies', post.reply_count], ['reposts', post.repost_count],
    ['likes', post.like_count], ['quotes', post.quote_count],
  ]
  return (
    <div className="card" style={{ padding: '10px 14px' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
        <strong>{post.full_name ?? post.bioguide_id}</strong>
        <span className="muted mono" style={{ fontSize: 11 }}>@{post.handle ?? '—'}</span>
        {post.party && <span className="pill">{post.party}{post.chamber}</span>}
        <span className="muted mono" style={{ marginLeft: 'auto', fontSize: 11 }}
          title={post.created_at}>{relTime(post.created_at)}</span>
      </div>
      {!!post.is_repost &&
        <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>
          ↻ reposted @{post.author_handle ?? post.author_did ?? 'unknown'}
        </div>}
      <div style={{ marginTop: 6, whiteSpace: 'pre-wrap', lineHeight: 1.45 }}>
        {post.text ?? <span className="muted">(no text)</span>}
      </div>
      <div className="muted mono" style={{ display: 'flex', gap: 14, marginTop: 8, fontSize: 11 }}>
        {counts.map(([label, n]) => n != null && <span key={label}>{n} {label}</span>)}
      </div>
    </div>
  )
}
