// The answer with clickable page citations, notes, sources, and copy / share buttons.
import { useState } from 'react'
import { Citation } from './Company.jsx'
import { CheckIcon, CopyIcon, LinkIcon } from './icons.jsx'

// parts: [{text}, {cite: [indices into citations]}] from the API
function Parts({ parts, citations, onCite }) {
  return parts.map((part, i) =>
    'cite' in part ? (
      part.cite.map((j) => <Citation key={`${i}-${j}`} citation={citations[j]} onOpen={onCite} />)
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}

function CopyButton({ label, done, getText }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(getText())
          setCopied(true)
          setTimeout(() => setCopied(false), 1800)
        } catch {
          // clipboard blocked: nothing to do
        }
      }}
      className="inline-flex min-h-9 items-center gap-1.5 rounded-md px-2.5 text-sm font-medium text-muted hover:bg-surface-2 hover:text-ink"
    >
      {copied ? <CheckIcon /> : label === 'Copy' ? <CopyIcon /> : <LinkIcon />}
      <span aria-live="polite">{copied ? done : label}</span>
    </button>
  )
}

function Meta({ answer }) {
  const items = [
    `${answer.llm_calls} LLM call${answer.llm_calls === 1 ? '' : 's'}`,
    answer.cached ? 'from cache' : null,
    answer.retrieval_s != null ? `retrieval ${answer.retrieval_s} s` : null,
    answer.llm_s != null && !answer.cached ? `LLM ${answer.llm_s} s` : null,
    answer.model ? answer.model : null,
  ].filter(Boolean)
  return <p className="tabular text-xs text-muted">{items.join(' · ')}</p>
}

export default function AnswerCard({ answer, copyText, shareLink, onCite }) {
  const actions = (
    <div className="flex items-center gap-1">
      <CopyButton label="Copy" done="Copied" getText={copyText} />
      <CopyButton label="Share link" done="Link copied" getText={shareLink} />
    </div>
  )

  if (answer.not_found) {
    return (
      <section className="rounded-xl border border-line bg-surface p-5 sm:p-6">
        <h2 className="text-lg font-semibold">Not found in the reports</h2>
        <p className="mt-1 text-muted">
          The selected reports don't contain enough to answer this, so AnnualLens doesn't guess.
          {answer.reason ? ` (${answer.reason})` : ''}
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <Meta answer={answer} />
          {actions}
        </div>
      </section>
    )
  }

  return (
    <section className="rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-6">
      <h2 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">Answer</h2>
      <p className="text-[17px] leading-8">
        <Parts parts={answer.parts} citations={answer.citations} onCite={onCite} />
      </p>
      {answer.notes.length > 0 && (
        <div className="mt-4 space-y-1.5 rounded-lg bg-note p-3.5 text-sm leading-6 text-note-ink">
          {answer.notes.map((note, i) => (
            <p key={i}>
              <span className="font-semibold">Note: </span>
              <Parts parts={note} citations={answer.citations} onCite={onCite} />
            </p>
          ))}
        </div>
      )}
      {answer.citations.length > 0 && (
        <div className="mt-5 border-t border-line pt-4">
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">Sources</h3>
          <ul className="flex flex-wrap gap-2">
            {answer.citations.map((c) => (
              <li key={c.label} className="flex items-center gap-1.5 text-sm">
                <Citation citation={c} onOpen={onCite} className="ml-0" />
                <span className="tabular text-xs text-muted">PDF p. {c.pdf_page}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
        <Meta answer={answer} />
        {actions}
      </div>
    </section>
  )
}
