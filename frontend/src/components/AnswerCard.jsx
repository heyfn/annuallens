// The answer with clickable citations. Each citation opens the report PDF at the cited page.

function CitationLink({ citation }) {
  return (
    <a
      href={citation.url}
      target="_blank"
      rel="noreferrer"
      title={`Open the ${citation.company} ${citation.fiscal_year} report at PDF page ${citation.pdf_page}`}
      className="mx-0.5 inline-block rounded bg-teal-50 px-1.5 py-0.5 align-baseline text-xs font-medium whitespace-nowrap text-teal-800 ring-1 ring-teal-200 hover:bg-teal-100"
    >
      {citation.label}
    </a>
  )
}

// parts: [{text}, {cite: [indices into citations]}] from the API
function Parts({ parts, citations }) {
  return parts.map((part, i) =>
    'cite' in part ? (
      part.cite.map((j) => <CitationLink key={`${i}-${j}`} citation={citations[j]} />)
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}

function Meta({ answer }) {
  const items = [
    `${answer.llm_calls} LLM call${answer.llm_calls === 1 ? '' : 's'}`,
    answer.cached ? 'cached' : null,
    answer.retrieval_s != null ? `retrieval ${answer.retrieval_s} s` : null,
    answer.llm_s != null ? `LLM ${answer.llm_s} s` : null,
    answer.provider ? `${answer.provider} ${answer.model}` : null,
  ].filter(Boolean)
  return <p className="mt-4 text-xs text-stone-400">{items.join(' · ')}</p>
}

export default function AnswerCard({ answer }) {
  if (answer.not_found) {
    return (
      <section className="rounded-lg border border-stone-200 bg-stone-100 p-5">
        <p className="font-medium text-stone-700">Not found in the reports</p>
        <p className="mt-1 text-sm text-stone-500">
          The selected reports don't contain enough to answer this, so AnnualLens doesn't guess.
          {answer.reason ? ` (${answer.reason})` : ''}
        </p>
        <Meta answer={answer} />
      </section>
    )
  }

  return (
    <section className="rounded-lg border border-stone-200 bg-white p-5 shadow-sm">
      <p className="leading-7">
        <Parts parts={answer.parts} citations={answer.citations} />
      </p>
      {answer.notes.length > 0 && (
        <div className="mt-4 space-y-1 rounded-md bg-amber-50 p-3 text-sm leading-6 text-amber-900">
          {answer.notes.map((note, i) => (
            <p key={i}>
              <span className="font-medium">Note: </span>
              <Parts parts={note} citations={answer.citations} />
            </p>
          ))}
        </div>
      )}
      {answer.citations.length > 0 && (
        <div className="mt-4 border-t border-stone-100 pt-3">
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-stone-500">Sources</h3>
          <ul className="space-y-0.5 text-sm">
            {answer.citations.map((c) => (
              <li key={c.label}>
                <a href={c.url} target="_blank" rel="noreferrer" className="text-teal-800 hover:underline">
                  {c.label}
                </a>
                <span className="text-stone-400"> · PDF page {c.pdf_page}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Meta answer={answer} />
    </section>
  )
}
