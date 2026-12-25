// The agent's raw steps as a timeline, filled in live while it works.
// Open while the agent runs; collapsed once the answer is in (the work card summarises it).
import { useEffect, useState } from 'react'
import { describeStep } from '../steps.js'
import { ChevronIcon } from './icons.jsx'

const DOT = {
  plan: 'bg-violet-500',
  retrieve: 'bg-sky-500',
  get_table: 'bg-sky-500',
  extract: 'bg-teal-500',
  'retry extract': 'bg-teal-500',
  resolve: 'bg-amber-500',
  calculate: 'bg-emerald-500',
  compose: 'bg-stone-400',
}

export default function Steps({ steps, sources, running }) {
  const [open, setOpen] = useState(running)
  useEffect(() => setOpen(running), [running])
  if (!steps.length && !running) return null

  return (
    <section className="rounded-xl border border-line bg-surface">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-5 py-3.5 text-left text-sm font-semibold"
      >
        <ChevronIcon className={`h-4 w-4 text-muted ${open ? 'rotate-90' : ''}`} />
        Agent steps
        <span className="font-normal text-muted">
          ({steps.length}
          {running ? ', running' : ''})
        </span>
      </button>
      {open && (
        <ol className="space-y-3 border-t border-line px-5 py-4">
          {steps.map((step, i) => {
            const { kind, title, lines, error } = describeStep(step, sources)
            return (
              <li key={i} className="flex gap-3">
                <span aria-hidden="true" className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${error ? 'bg-red-500' : (DOT[kind] ?? 'bg-stone-400')}`} />
                <div className="min-w-0">
                  <div className={`text-sm font-medium ${error ? 'text-error-ink' : ''}`}>{title}</div>
                  {lines.map((line, j) => (
                    <div key={j} className="font-mono text-xs leading-5 break-words whitespace-pre-wrap text-muted">
                      {line}
                    </div>
                  ))}
                </div>
              </li>
            )
          })}
          {running && (
            <li className="flex items-center gap-3 text-sm text-muted">
              <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-accent" />
              working…
            </li>
          )}
        </ol>
      )}
    </section>
  )
}
