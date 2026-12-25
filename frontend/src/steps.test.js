import { describe, expect, test } from 'vitest'
import { amount, describeStep, replaceMarkers, sourceName } from './steps.js'

const sources = [{ label: 'Wipro FY25, p. 287' }, { label: 'Wipro FY24, p. 258' }]

describe('source names', () => {
  test('S numbers become page labels once sources are known', () => {
    expect(sourceName(2, sources)).toBe('Wipro FY24, p. 258')
    expect(sourceName(3, sources)).toBe('S3')
    expect(sourceName(1)).toBe('S1')
    expect(replaceMarkers('gave 20.89 INR [S2]; used [S1]', sources)).toBe(
      'gave 20.89 INR [Wipro FY24, p. 258]; used [Wipro FY25, p. 287]',
    )
  })
})

test('amounts use Indian digit grouping', () => {
  expect(amount(4199550, 'INR')).toBe('41,99,550 INR')
  expect(amount(20.306513, '%')).toBe('20.3065 %')
  expect(amount('12.56', null)).toBe('12.56')
})

test('plan, retrieve, calculate and errors', () => {
  const plan = describeStep({
    step: 'plan', answerable: true,
    variables: [{ name: 'eps_25', metric: 'basic EPS', company: 'Wipro', period: 'FY25', basis: 'consolidated' }],
    calculations: [{ name: 'chg', expression: 'pct_change(eps_25, eps_24)', unit: '%' }],
  })
  expect(plan.title).toBe('Plan: find 1 value, 1 calculation')
  expect(plan.lines).toEqual(['eps_25: basic EPS · Wipro FY25 · consolidated', 'chg = pct_change(eps_25, eps_24) (%)'])

  const search = describeStep({ step: 'retrieve', query: 'EPS', company: 'TCS', fiscal_year: 'FY25', pages: [] })
  expect(search).toEqual({ kind: 'retrieve', title: 'Search TCS FY25', lines: ['"EPS"', 'nothing found'] })

  const calc = describeStep({ step: 'calculate', name: 'chg', expression: 'a - b', inputs: { a: { value: 3, unit: '%' } }, value: 1.5, unit: '%' })
  expect(calc.lines).toEqual(['a - b', 'with a = 3 %', '= 1.5 %'])

  expect(describeStep({ step: 'calculate', name: 'x', expression: 'a/0', error: 'division by zero' }).error).toBe(true)
  expect(describeStep({ step: 'plan', error: 'invalid JSON' })).toMatchObject({ title: 'Plan failed', error: true })
})

test('extract flags values not printed in their passage', () => {
  const step = describeStep(
    { step: 'extract', passages: 2, candidates: [{ name: 'eps', value: 12.56, unit: 'INR', source: 1, verified: false }], missing: [{ name: 'hc', query: 'headcount' }] },
    sources,
  )
  expect(step.lines).toEqual(['eps = 12.56 INR · Wipro FY25, p. 287 · not printed in that passage', 'missing hc: search "headcount"'])
})
