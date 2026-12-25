// The agent's steps -> what the "How the answer was worked out" card shows: the plan, each
// value with its company, year and page, the notes, and each calculation written out.
import { amount } from './steps.js'

const FUNCTION_NAMES = new Set(['abs', 'round', 'min', 'max', 'pct_change'])

function number(value) {
  if (typeof value !== 'number') return String(value)
  return value.toLocaleString('en-IN', { maximumFractionDigits: Number.isInteger(value) ? 0 : 4 })
}

function result(value, unit) {
  const shown = typeof value === 'number' ? value.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : String(value)
  if (!unit) return shown
  return unit === '%' ? `${shown}%` : `${shown} ${unit}`
}

// "pct_change(eps_25, eps_24)" with {eps_25: 12.56, eps_24: 10.44}
//   -> "(12.56 − 10.44) / 10.44 × 100 = 20.31%"
export function writeCalculation(expression, inputs = {}, value, unit) {
  const arg = String.raw`([A-Za-z_]\w*|\d+(?:\.\d+)?)`
  let text = expression.replace(
    new RegExp(String.raw`pct_change\(\s*${arg}\s*,\s*${arg}\s*\)`, 'g'),
    (_, a, b) => `(${a} - ${b}) / ${b} * 100`,
  )
  // Operators first, while every minus in the text is still an operator ...
  text = text
    .replace(/\s*\*\s*/g, ' × ')
    .replace(/(\S)\s*-\s*/g, '$1 − ')
    .replace(/\s*\/\s*/g, ' / ')
    .replace(/\s+/g, ' ')
    .trim()
  // ... then the values; a negative one right after an operator gets brackets: 6.06 − (−0.75)
  text = text.replace(/[A-Za-z_]\w*/g, (name, offset, whole) => {
    if (!(name in inputs) || FUNCTION_NAMES.has(name)) return name
    const shown = number(inputs[name].value).replace(/^-/, '−')
    return shown.startsWith('−') && /[−+×/]\s*$/.test(whole.slice(0, offset)) ? `(${shown})` : shown
  })
  return value === undefined ? text : `${text} = ${result(value, unit).replace(/^-/, '−')}`
}

// "restated: ... 10.44 INR [S1], ... 20.89 INR [S2]; ..." -> [{text}, {source: 0}, ...]
export function noteParts(note) {
  const parts = []
  let last = 0
  for (const m of note.matchAll(/\[S(\d+)\]/g)) {
    if (m.index > last) parts.push({ text: note.slice(last, m.index) })
    parts.push({ source: Number(m[1]) - 1 })
    last = m.index + m[0].length
  }
  if (last < note.length) parts.push({ text: note.slice(last) })
  return parts
}

export function summarizeWork(steps, sources = []) {
  const plan = [...steps].reverse().find((s) => s.step === 'plan' && !s.error)
  const resolveStep = [...steps].reverse().find((s) => s.step === 'resolve')
  const vars = Object.fromEntries((plan?.variables ?? []).map((v) => [v.name, v]))

  const values = Object.entries(resolveStep?.values ?? {}).map(([name, v]) => ({
    name,
    metric: vars[name]?.metric ?? name,
    company: vars[name]?.company ?? sources[v.source - 1]?.company,
    period: vars[name]?.period ?? v.report,
    basis: v.basis,
    amount: amount(v.value, v.unit),
    source: sources[v.source - 1] ?? null,
    report: v.report,
    verified: v.verified !== false,
    notes: (v.notes ?? []).map(noteParts),
  }))

  const calculations = steps
    .filter((s) => s.step === 'calculate')
    .map((s) =>
      s.error
        ? { name: s.name, text: writeCalculation(s.expression ?? '', s.inputs), error: s.error }
        : { name: s.name, text: writeCalculation(s.expression, s.inputs, s.value, s.unit) },
    )

  return {
    plan: plan
      ? { answerable: plan.answerable !== false, variables: plan.variables ?? [], calculations: plan.calculations ?? [] }
      : null,
    values,
    missing: resolveStep?.missing ?? [],
    calculations,
  }
}
