// Share links (?q=...&reports=TCS-FY25,Wipro-FY25) and the copy-answer text.

export function shareUrl(base, question, chosen) {
  const url = new URL(base)
  url.search = ''
  url.hash = ''
  url.searchParams.set('q', question)
  if (chosen) url.searchParams.set('reports', chosen.map((r) => `${r.company}-${r.fiscal_year}`).join(','))
  return url.toString()
}

// -> {question, reports: Set of "Company|FY" keys, or null for all}
export function readShareParams(search) {
  const params = new URLSearchParams(search)
  const reports = params.get('reports')
  return {
    question: params.get('q') ?? '',
    reports: reports ? new Set(reports.split(',').map((r) => r.replace(/-(?=FY\d+$)/, '|'))) : null,
  }
}

export function answerAsText(question, answer) {
  const lines = [question, '', answer.answer]
  if (answer.citations.length) {
    lines.push('', 'Sources:')
    for (const c of answer.citations) lines.push(`- ${c.label} (PDF page ${c.pdf_page})`)
  }
  return lines.join('\n')
}
