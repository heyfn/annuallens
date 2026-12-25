// The agent's steps as a timeline, filled in live while the agent works.
import { describeStep } from '../steps.js'

const DOT = {
  plan: 'bg-violet-500',
  retrieve: 'bg-sky-500',
  get_table: 'bg-sky-500',
  extract: 'bg-teal-600',
  'retry extract': 'bg-teal-600',
  resolve: 'bg-amber-500',
  calculate: 'bg-emerald-600',
  compose: 'bg-stone-500',
}

export default function Steps({ steps, sources, running }) {
  if (!steps.length && !running) return null
  return (
    <details open className="rounded-lg border border-stone-200 bg-white p-4">
      <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-stone-500">
        Agent steps ({steps.length})
      </summary>
      <ol className="mt-3 space-y-3">
        {steps.map((step, i) => {
          const { kind, title, lines, error } = describeStep(step, sources)
          return (
            <li key={i} className="flex gap-3">
              <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${error ? 'bg-red-500' : (DOT[kind] ?? 'bg-stone-400')}`} />
              <div className="min-w-0">
                <div className={`text-sm font-medium ${error ? 'text-red-700' : ''}`}>{title}</div>
                {lines.map((line, j) => (
                  <div key={j} className="font-mono text-xs leading-5 break-words whitespace-pre-wrap text-stone-500">
                    {line}
                  </div>
                ))}
              </div>
            </li>
          )
        })}
        {running && (
          <li className="flex items-center gap-3 text-sm text-stone-400">
            <span className="h-2 w-2 animate-pulse rounded-full bg-teal-600" />
            working…
          </li>
        )}
      </ol>
    </details>
  )
}
