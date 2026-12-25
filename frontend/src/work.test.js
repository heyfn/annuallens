import { expect, test } from 'vitest'
import { noteParts, summarizeWork, writeCalculation } from './work.js'

const EPS = { eps_25: { value: 12.56, unit: 'INR' }, eps_24: { value: 10.44, unit: 'INR' } }

test('calculations are written out with their inputs', () => {
  expect(writeCalculation('pct_change(eps_25, eps_24)', EPS, 20.306513, '%')).toBe('(12.56 − 10.44) / 10.44 × 100 = 20.31%')
  expect(writeCalculation('eps_25 / eps_24 - 1', EPS, 0.2031, null)).toBe('12.56 / 10.44 − 1 = 0.2')
  expect(writeCalculation('max(a, b) - min(a, b)', { a: { value: 6.06 }, b: { value: -0.75 } }, 6.81, 'pp'))
    .toBe('max(6.06, −0.75) − min(6.06, −0.75) = 6.81 pp')
  expect(writeCalculation('rev_25*100', { rev_25: { value: 255324 } })).toBe('2,55,324 × 100')
  expect(writeCalculation('a - b', { a: { value: 6.06 }, b: { value: -0.75 } }, 6.81, 'pp')).toBe('6.06 − (−0.75) = 6.81 pp')
  expect(writeCalculation('pct_change(a, b)', { a: { value: 90 }, b: { value: 100 } }, -10, '%')).toBe('(90 − 100) / 100 × 100 = −10%')
})

test('note markers become source references', () => {
  expect(noteParts('gave 20.89 INR [S2]; used')).toEqual([{ text: 'gave 20.89 INR ' }, { source: 1 }, { text: '; used' }])
})

test('summary joins plan variables, resolved values and sources', () => {
  const sources = [{ label: 'Wipro FY25, p. 287', company: 'Wipro' }, { label: 'Wipro FY24, p. 258', company: 'Wipro' }]
  const steps = [
    { step: 'plan', answerable: true,
      variables: [{ name: 'eps_24', metric: 'basic EPS', company: 'Wipro', period: 'FY24', basis: 'consolidated' }],
      calculations: [{ name: 'chg', expression: 'pct_change(eps_25, eps_24)', unit: '%' }] },
    { step: 'retrieve', query: 'q', company: 'Wipro', fiscal_year: 'FY25', pages: [273] },
    { step: 'resolve', missing: [], values: {
      eps_24: { value: 10.44, unit: 'INR', basis: 'consolidated', source: 1, verified: true, report: 'FY25',
                notes: ['restated: FY24 report gave 20.89 INR [S2]'] } } },
    { step: 'calculate', name: 'chg', expression: 'pct_change(eps_25, eps_24)', inputs: EPS, value: 20.3065, unit: '%' },
    { step: 'calculate', name: 'bad', expression: 'a / b', inputs: {}, error: 'division by zero' },
  ]
  const work = summarizeWork(steps, sources)
  expect(work.values).toEqual([{
    name: 'eps_24', metric: 'basic EPS', company: 'Wipro', period: 'FY24', basis: 'consolidated', amount: '10.44 INR',
    source: sources[0], report: 'FY25', verified: true,
    notes: [[{ text: 'restated: FY24 report gave 20.89 INR ' }, { source: 1 }]],
  }])
  expect(work.calculations).toEqual([
    { name: 'chg', text: '(12.56 − 10.44) / 10.44 × 100 = 20.31%' },
    { name: 'bad', text: 'a / b', error: 'division by zero' },
  ])
  expect(work.plan.calculations).toHaveLength(1)
})

test('no steps, no summary', () => {
  expect(summarizeWork([])).toEqual({ plan: null, values: [], missing: [], calculations: [] })
})
