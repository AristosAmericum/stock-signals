import { useState } from 'react'
import { api, type Annotation, type Verdict } from '../../lib/api'
import { Section } from './Kv'
import { errMsg, fmtTs } from './evidence'

// The operator's read on ONE decision. The verdict separates process from
// outcome deliberately: a trade can make money and still be `wrong`, and a
// rejected proposal that would have paid can still be `sound`.

const VERDICTS: { v: Verdict; help: string }[] = [
  { v: 'sound', help: 'Right call on the evidence available at the time, whatever the outcome.' },
  { v: 'lucky', help: 'Good outcome, bad process — do not repeat it.' },
  { v: 'wrong', help: 'Bad call on the evidence available at the time.' },
]

export default function VerdictForm({ refKind, refId, annotations, onSaved }: {
  refKind: string
  refId: number
  annotations: Annotation[]
  onSaved: () => void
}) {
  const latest = annotations.find((a) => a.verdict) ?? null
  const [verdict, setVerdict] = useState<Verdict | null>(latest?.verdict ?? null)
  const [text, setText] = useState('')
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const submit = () => {
    if (!verdict && !text.trim()) return
    setSaving(true); setErr(null)
    api.annotate({ ref_kind: refKind, ref_id: refId, verdict, text: text.trim() })
      .then(() => { setText(''); onSaved() })
      .catch((e) => setErr(errMsg(e)))
      .finally(() => setSaving(false))
  }

  return (
    <Section title="verdict" hint="process, not P&L">
      <div className="dsc-verdict-row">
        <div className="verdict" role="group" aria-label="verdict">
          {VERDICTS.map(({ v, help }) => (
            <button key={v} title={help} aria-pressed={verdict === v}
              onClick={() => setVerdict(verdict === v ? null : v)}>
              {v}
            </button>
          ))}
        </div>
        <button className="btn btn-sm btn-cold" disabled={saving || (!verdict && !text.trim())}
          onClick={submit}>{saving ? 'saving…' : 'save'}</button>
      </div>
      <textarea
        className="dsc-note-input" rows={3} value={text}
        aria-label="note"
        placeholder="what you actually think happened here…"
        onChange={(e) => setText(e.target.value)}
      />
      {err && <div className="muted mono dsc-note neg">could not save — {err}</div>}
      {annotations.length > 0 && (
        <ul className="dsc-annots">
          {annotations.map((a) => (
            <li key={a.id}>
              <span className="mono muted">{fmtTs(a.created_at)}</span>
              {a.verdict && <span className={`pill dsc-verdict-${a.verdict}`}>{a.verdict}</span>}
              <span>{a.text}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}
