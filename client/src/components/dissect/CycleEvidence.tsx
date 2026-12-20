import type { Json } from '../../lib/api'
import { KvGrid, Section } from './Kv'
import { DASH, fmtNum, fmtTs, num, obj, parsedObj, str } from './evidence'

// A cycle row is the machine failing to decide: a conductor job that errored or
// was abandoned by the watchdog, or a run that was killed or skipped. It is in
// the ledger because a decision not made is still a decision the month made.

export default function CycleEvidence({ ev }: { ev: Record<string, Json> }) {
  const job = obj(ev.job_run)
  const run = obj(ev.run)
  // `runs.summary` is stored as JSON TEXT and the run branch of the evidence
  // payload hands it back verbatim (unlike the score/skip branches, which
  // parse it), so unwrap the string here or the block never renders.
  const summary = parsedObj(run.summary)
  return (
    <>
      {Object.keys(job).length > 0 && (
        <Section title="conductor job" hint={str(job.job) ?? undefined}>
          <KvGrid rows={[
            { k: 'job', v: str(job.job) },
            { k: 'status', v: str(job.status), cls: 'neg' },
            { k: 'slot day', v: str(job.slot_day) },
            { k: 'started', v: fmtTs(str(job.started_at)) },
            { k: 'finished', v: fmtTs(str(job.finished_at)) },
            { k: 'duration', v: job.duration_s == null ? null : `${fmtNum(num(job.duration_s), 1)}s` },
            { k: 'notes', v: str(job.notes) },
          ]} />
          <div className="muted mono dsc-note">
            A job abandoned as `timeout` was left running by the watchdog so the daemon's
            ticks and watchers could continue — it did not trade.
          </div>
        </Section>
      )}

      {Object.keys(run).length > 0 && (
        <Section title="run" hint={str(run.status) ?? undefined}>
          <KvGrid rows={[
            { k: 'run', v: `#${fmtNum(num(run.id), 0)}` },
            { k: 'status', v: str(run.status) },
            { k: 'started', v: fmtTs(str(run.started_at)) },
            { k: 'finished', v: fmtTs(str(run.finished_at)) },
            { k: 'dry run', v: num(run.dry_run) ? 'yes' : 'no' },
          ]} />
          {Object.keys(summary).length > 0 && (
            <KvGrid rows={Object.entries(summary).map(([k, v]) => ({
              k,
              v: typeof v === 'number' ? fmtNum(v, 2)
                : typeof v === 'string' ? v : JSON.stringify(v),
            }))} />
          )}
        </Section>
      )}

      {!Object.keys(job).length && !Object.keys(run).length && (
        <div className="empty">{DASH} no job or run row behind this key</div>
      )}
    </>
  )
}
