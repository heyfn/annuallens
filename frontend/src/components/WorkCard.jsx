// "How the answer was worked out": the plan, the values found (company, year, page), notes on
// restated or standalone figures, and each calculation written out with its inputs.
import { summarizeWork } from '../work.js'
import { Citation, CompanyBadge } from './Company.jsx'

const capital = (s) => s.charAt(0).toUpperCase() + s.slice(1)

function Note({ parts, sources, onCite }) {
  return (
    <p className="text-sm leading-6 text-note-ink">
      {parts.map((p, i) =>
        'source' in p && sources[p.source] ? (
          <Citation key={i} citation={sources[p.source]} onOpen={onCite} />
        ) : (
          <span key={i}>{i === 0 && p.text ? capital(p.text) : (p.text ?? '')}</span>
        ),
      )}
    </p>
  )
}

function Heading({ children }) {
  return <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">{children}</h3>
}

export default function WorkCard({ steps, sources, onCite }) {
  const work = summarizeWork(steps, sources)
  if (!work.plan) return null
  const { plan, values, missing, calculations } = work

  return (
    <section className="space-y-5 rounded-xl border border-line bg-surface p-5 sm:p-6">
      <h2 className="text-base font-semibold">How the answer was worked out</h2>

      <div>
        <Heading>Plan</Heading>
        {plan.answerable ? (
          <>
            <p className="mb-2 text-sm text-muted">
              Find {plan.variables.length} value{plan.variables.length === 1 ? '' : 's'}
              {plan.calculations.length
                ? `, then compute ${plan.calculations.map((c) => c.name).join(', ')} with the calculator`
                : ''}
              .
            </p>
            <ul className="flex flex-wrap gap-2">
              {plan.variables.map((v) => (
                <li key={v.name} className="flex items-center gap-1.5 rounded-lg border border-line px-2 py-1 text-sm">
                  <CompanyBadge company={v.company}>
                    {v.company} {v.period}
                  </CompanyBadge>
                  {v.metric}
                  {v.basis && <span className="text-muted">({v.basis})</span>}
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="text-sm text-muted">Nothing in the selected reports matches this question.</p>
        )}
      </div>

      {values.length > 0 && (
        <div>
          <Heading>Values found</Heading>
          <ul className="divide-y divide-line rounded-lg border border-line">
            {values.map((v) => (
              <li key={v.name} className="space-y-2 p-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <CompanyBadge company={v.company}>
                    {v.company} {v.period}
                  </CompanyBadge>
                  <span className="text-sm font-medium">{v.metric}</span>
                  <span className="tabular ml-auto text-base font-semibold">{v.amount}</span>
                </div>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                  {v.source && (
                    <>
                      <span>Source</span>
                      <Citation citation={v.source} onOpen={onCite} className="ml-0" />
                    </>
                  )}
                  {v.basis && <span>· {v.basis}</span>}
                  {v.report && v.period && v.report !== v.period && <span>· from the {v.report} report (comparative column)</span>}
                  {!v.verified && <span className="font-semibold text-error-ink">· not found printed in that passage</span>}
                </div>
                {v.notes.length > 0 && (
                  <div className="space-y-1 rounded-md bg-note px-3 py-2">
                    {v.notes.map((parts, i) => (
                      <Note key={i} parts={parts} sources={sources} onCite={onCite} />
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {missing.length > 0 && <p className="mt-2 text-sm text-error-ink">Not found: {missing.join(', ')}</p>}
        </div>
      )}

      {calculations.length > 0 && (
        <div>
          <Heading>Calculations</Heading>
          <ul className="space-y-2">
            {calculations.map((c, i) => (
              <li key={i} className="rounded-lg bg-surface-2 px-3 py-2.5">
                <div className="text-xs text-muted">{c.name}</div>
                <div className="tabular font-mono text-sm break-words">{c.text}</div>
                {c.error && <div className="text-sm text-error-ink">Failed: {c.error}</div>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
