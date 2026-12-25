// Agent steps (agent/agent.py) -> a title and detail lines for the steps panel.
// Mirrors agent/ask.py's show_step, which prints the same steps in the CLI.

// Steps name passages S1, S2, ...; once the answer arrives, `sources` gives their pages.
export function sourceName(n, sources = []) {
  return sources[n - 1]?.label ?? `S${n}`
}

export function replaceMarkers(text, sources = []) {
  return String(text).replace(/\[S(\d+)\]/g, (_, n) => `[${sourceName(Number(n), sources)}]`)
}

export function amount(value, unit) {
  let shown = String(value ?? '')
  if (typeof value === 'number') {
    shown = value.toLocaleString('en-IN', { maximumFractionDigits: Number.isInteger(value) ? 0 : 4 })
  }
  return `${shown} ${unit ?? ''}`.trim()
}

const TITLES = {
  plan: 'Plan',
  retrieve: 'Search',
  get_table: 'Read table',
  extract: 'Read passages',
  'retry extract': 'Re-read passages',
  resolve: 'Pick values',
  calculate: 'Calculate',
  compose: 'Write the answer',
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

export function describeStep(step, sources = []) {
  const kind = step.step
  const name = TITLES[kind] ?? kind
  if (step.error && kind !== 'calculate') return { kind, title: `${name} failed`, lines: [step.error], error: true }

  switch (kind) {
    case 'plan': {
      const vars = step.variables ?? []
      const calcs = step.calculations ?? []
      if (step.answerable === false) return { kind, title: 'Plan: not answerable from these reports', lines: [] }
      return {
        kind,
        title: `Plan: find ${plural(vars.length, 'value')}${calcs.length ? `, ${plural(calcs.length, 'calculation')}` : ''}`,
        lines: [
          ...vars.map((v) => `${v.name}: ${v.metric} · ${v.company} ${v.period}${v.basis ? ` · ${v.basis}` : ''}`),
          ...calcs.map((c) => `${c.name} = ${c.expression}${c.unit ? ` (${c.unit})` : ''}`),
        ],
      }
    }
    case 'retrieve':
      return {
        kind,
        title: `Search ${step.company} ${step.fiscal_year}`,
        lines: [`"${step.query}"`, step.pages?.length ? `PDF pages ${step.pages.join(', ')}` : 'nothing found'],
      }
    case 'get_table':
      return { kind, title: `Read table ${step.table_id}`, lines: [`PDF pages ${(step.pages ?? []).join(', ')}`] }
    case 'extract':
    case 'retry extract':
      return {
        kind,
        title: `${name}: ${plural(step.passages, 'passage')}`,
        lines: [
          ...(step.candidates ?? []).map(
            (c) =>
              `${c.name} = ${amount(c.value, c.unit)}${c.basis ? ` · ${c.basis}` : ''} · ${sourceName(c.source, sources)}` +
              (c.verified === false ? ' · not printed in that passage' : ''),
          ),
          ...(step.missing ?? []).map((m) => `missing ${m.name}${m.query ? `: search "${m.query}"` : ''}`),
        ],
      }
    case 'resolve':
      return {
        kind,
        title: name,
        lines: [
          ...Object.entries(step.values ?? {}).flatMap(([n, v]) => [
            `${n} = ${amount(v.value, v.unit)} from the ${v.report} report (${sourceName(v.source, sources)})`,
            ...(v.notes ?? []).map((note) => `  ${replaceMarkers(note, sources)}`),
          ]),
          ...(step.missing?.length ? [`still missing: ${step.missing.join(', ')}`] : []),
        ],
      }
    case 'calculate': {
      const title = `Calculate ${step.name ?? ''}`.trim()
      if (step.error) return { kind, title: `${title} failed`, lines: [step.expression, step.error], error: true }
      const inputs = Object.entries(step.inputs ?? {}).map(([n, i]) => `${n} = ${amount(i.value, i.unit)}`)
      return { kind, title, lines: [step.expression, ...(inputs.length ? [`with ${inputs.join(', ')}`] : []), `= ${amount(step.value, step.unit)}`] }
    }
    case 'compose':
      return { kind, title: name, lines: [] }
    default:
      return { kind, title: name, lines: [] }
  }
}
