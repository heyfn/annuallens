// Corpus size and eval accuracy, from /api/info (read from the data and eval result files).
const num = (n) => n.toLocaleString('en-IN')
const pct = (e) => `${Math.round((100 * e.correct) / e.total)}%`

function Tile({ value, label }) {
  return (
    <div className="rounded-lg bg-surface-2 px-3 py-2.5 sm:px-3.5">
      <div className="tabular text-base font-semibold sm:text-lg">{value}</div>
      <div className="text-xs text-muted">{label}</div>
    </div>
  )
}

function Accuracy({ name, result }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-sm">
      <span className="text-muted">{name}</span>
      {result ? (
        <span className="tabular font-semibold">
          {pct(result)} <span className="font-normal text-muted">({result.correct}/{result.total})</span>
        </span>
      ) : (
        <span className="text-muted italic">evaluation in progress</span>
      )}
    </div>
  )
}

export default function Stats({ info }) {
  if (!info) return null
  const { stats, eval: ev } = info
  const total = ev.agent?.total ?? ev.answer?.total
  return (
    <section aria-label="System overview" className="grid grid-cols-3 gap-2 @3xl:grid-cols-4">
      <Tile value={stats.reports} label="annual reports" />
      <Tile value={num(stats.pages)} label="pages parsed" />
      <Tile value={num(stats.passages)} label="passages indexed" />
      <div className="col-span-3 space-y-1 rounded-lg bg-surface-2 px-3.5 py-2.5 @3xl:col-span-1">
        <div className="text-xs text-muted">Accuracy{total ? ` on ${total} test questions` : ''}</div>
        <Accuracy name="Agent" result={ev.agent} />
        <Accuracy name="Basic RAG" result={ev.answer} />
      </div>
    </section>
  )
}
