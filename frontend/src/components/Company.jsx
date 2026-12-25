// Company colours: text badges, no logos. Colour pairs are contrast-checked in theme.test.js.
const STYLE = {
  Infosys: 'bg-infosys text-infosys-ink',
  TCS: 'bg-tcs text-tcs-ink',
  Wipro: 'bg-wipro text-wipro-ink',
}

export const companyClass = (company) => STYLE[company] ?? 'bg-surface-2 text-ink'

export function CompanyBadge({ company, children, className = '' }) {
  return (
    <span className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-xs font-semibold ${companyClass(company)} ${className}`}>
      {children ?? company}
    </span>
  )
}

// A page citation, coloured by company. A plain click calls onOpen (the in-app PDF panel);
// ctrl/cmd/shift/middle click keeps the browser's own "open in new tab".
export function Citation({ citation, onOpen, className = '' }) {
  return (
    <a
      href={citation.url}
      target="_blank"
      rel="noreferrer"
      onClick={(e) => {
        if (!onOpen || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return
        e.preventDefault()
        onOpen(citation)
      }}
      title={`${citation.company} ${citation.fiscal_year} report, PDF page ${citation.pdf_page}`}
      className={`ml-1 inline-flex items-center rounded-md px-1.5 py-0.5 align-baseline text-xs font-semibold whitespace-nowrap underline-offset-2 hover:underline ${companyClass(citation.company)} ${className}`}
    >
      {citation.label}
    </a>
  )
}
