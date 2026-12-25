import { expect, test } from 'vitest'
import { answerAsText, readShareParams, shareUrl } from './share.js'

test('share link round trip, with and without a report subset', () => {
  const all = shareUrl('http://localhost:5173/?q=old#x', 'TCS revenue growth?', null)
  expect(all).toBe('http://localhost:5173/?q=TCS+revenue+growth%3F')
  expect(readShareParams(new URL(all).search)).toEqual({ question: 'TCS revenue growth?', reports: null })

  const some = shareUrl('http://localhost:5173/', 'EPS?', [{ company: 'TCS', fiscal_year: 'FY25' }, { company: 'Wipro', fiscal_year: 'FY24' }])
  expect(readShareParams(new URL(some).search).reports).toEqual(new Set(['TCS|FY25', 'Wipro|FY24']))
})

test('copied answer lists its sources', () => {
  const text = answerAsText('Q?', { answer: 'A [TCS FY25, p. 9].', citations: [{ label: 'TCS FY25, p. 9', pdf_page: 11 }] })
  expect(text).toBe('Q?\n\nA [TCS FY25, p. 9].\n\nSources:\n- TCS FY25, p. 9 (PDF page 11)')
})
