// Checkboxes for the indexed reports, grouped by company. `selected` is a Set of "Company|FY" keys.
export const reportKey = (r) => `${r.company}|${r.fiscal_year}`

export default function ReportPicker({ reports, selected, onChange, disabled }) {
  const companies = [...new Set(reports.map((r) => r.company))]
  const all = selected.size === reports.length
  if (!reports.length) return <p className="text-sm text-stone-400">Loading reports…</p>

  const toggle = (key) => {
    const next = new Set(selected)
    next.has(key) ? next.delete(key) : next.add(key)
    onChange(next)
  }

  return (
    <fieldset disabled={disabled} className="space-y-4">
      <div className="flex items-baseline justify-between">
        <legend className="text-xs font-semibold uppercase tracking-wide text-stone-500">Reports</legend>
        <button
          type="button"
          className="text-xs text-teal-700 hover:underline disabled:text-stone-400"
          onClick={() => onChange(all ? new Set() : new Set(reports.map(reportKey)))}
        >
          {all ? 'Clear' : 'Select all'}
        </button>
      </div>
      {companies.map((company) => (
        <div key={company}>
          <div className="mb-1 text-sm font-medium">{company}</div>
          <div className="space-y-1">
            {reports
              .filter((r) => r.company === company)
              .map((r) => (
                <div key={reportKey(r)} className="flex items-center justify-between text-sm">
                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      className="accent-teal-700"
                      checked={selected.has(reportKey(r))}
                      onChange={() => toggle(reportKey(r))}
                    />
                    {r.fiscal_year}
                  </label>
                  <a href={r.pdf} target="_blank" rel="noreferrer" className="text-xs text-stone-400 hover:text-teal-700">
                    PDF
                  </a>
                </div>
              ))}
          </div>
        </div>
      ))}
    </fieldset>
  )
}
