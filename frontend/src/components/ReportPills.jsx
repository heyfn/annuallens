// Which reports to search: one toggle pill per report, grouped by company.
// `selected` is a Set of "Company|FY" keys.
import { companyClass } from './Company.jsx'

export const reportKey = (r) => `${r.company}|${r.fiscal_year}`

export default function ReportPills({ reports, selected, onChange, disabled }) {
  if (!reports.length) return <p className="text-sm text-muted">Loading reports…</p>
  const companies = [...new Set(reports.map((r) => r.company))]
  const all = selected.size === reports.length

  const toggle = (key) => {
    const next = new Set(selected)
    next.has(key) ? next.delete(key) : next.add(key)
    onChange(next)
  }

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2" role="group" aria-label="Reports to search">
      <span className="text-sm text-muted">Search in</span>
      {companies.map((company) => (
        <div key={company} className="flex items-center gap-1">
          <span className="mr-0.5 text-sm font-medium">{company}</span>
          {reports
            .filter((r) => r.company === company)
            .map((r) => {
              const on = selected.has(reportKey(r))
              return (
                <button
                  key={reportKey(r)}
                  type="button"
                  disabled={disabled}
                  aria-pressed={on}
                  aria-label={`${company} ${r.fiscal_year}`}
                  onClick={() => toggle(reportKey(r))}
                  className={`min-h-8 rounded-md px-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed ${
                    on ? companyClass(company) : 'border border-line text-muted line-through hover:text-ink'
                  }`}
                >
                  {r.fiscal_year}
                </button>
              )
            })}
        </div>
      ))}
      <button
        type="button"
        disabled={disabled}
        onClick={() => onChange(all ? new Set() : new Set(reports.map(reportKey)))}
        className="text-sm font-medium text-accent hover:underline"
      >
        {all ? 'Clear' : 'All'}
      </button>
    </div>
  )
}
