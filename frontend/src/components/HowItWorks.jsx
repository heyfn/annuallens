// A collapsible "How it works" panel with the ingestion and question pipelines.
import { useState } from 'react'
import { ChevronIcon } from './icons.jsx'

const INGEST = [
  ['Annual reports', '6 PDFs: Infosys, TCS, Wipro, FY24 and FY25'],
  ['Parse', 'Docling: text, tables and printed page numbers'],
  ['Chunk', 'By section heading; tables kept as rows and columns'],
  ['Index', 'BM25 keywords + bge-small vectors'],
]

const ANSWER = [
  ['Plan', 'Which values to find, per company and year, and what to compute', 'LLM'],
  ['Retrieve', 'BM25 + vector search, fused, then reranked', 'code'],
  ['Extract', 'Read values from passages; each is checked against the passage text', 'LLM'],
  ['Resolve', 'Prefer consolidated figures; use restated ones from the later report', 'code'],
  ['Calculate', 'A safe calculator does all arithmetic, never the LLM', 'code'],
  ['Compose', 'Write the answer; every number cites its page', 'LLM'],
]

function Pipeline({ title, steps }) {
  return (
    <div>
      <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">{title}</h3>
      <ol className={`grid gap-2 md:gap-5 ${steps.length === 4 ? 'md:grid-cols-4' : 'md:grid-cols-6'}`}>
        {steps.map(([name, detail, kind], i) => (
          <li
            key={name}
            className={`relative rounded-lg border border-line bg-surface p-3 ${
              i < steps.length - 1
                ? "md:after:absolute md:after:top-1/2 md:after:-right-4 md:after:-translate-y-1/2 md:after:text-muted md:after:content-['→']"
                : ''
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-semibold">
                <span className="tabular mr-1.5 text-muted">{i + 1}</span>
                {name}
              </span>
              {kind && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                    kind === 'LLM' ? 'bg-accent-soft text-accent-soft-ink' : 'bg-surface-2 text-muted'
                  }`}
                >
                  {kind}
                </span>
              )}
            </div>
            <p className="mt-1 text-xs leading-5 text-muted">{detail}</p>
          </li>
        ))}
      </ol>
    </div>
  )
}

export default function HowItWorks() {
  const [open, setOpen] = useState(false)
  return (
    <section className="rounded-xl border border-line bg-surface">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-5 py-3.5 text-left text-sm font-semibold"
      >
        <ChevronIcon className={`h-4 w-4 text-muted ${open ? 'rotate-90' : ''}`} />
        How it works
      </button>
      {open && (
        <div className="space-y-5 border-t border-line bg-bg/50 px-5 py-5">
          <Pipeline title="Once per report" steps={INGEST} />
          <Pipeline title="For each question" steps={ANSWER} />
          <p className="text-sm text-muted">
            The LLM decides what to look up and writes the text; code fetches passages, picks between
            conflicting figures and does the arithmetic. Citations are added by code from the passages
            used, so a page number can't be invented.
          </p>
        </div>
      )}
    </section>
  )
}
