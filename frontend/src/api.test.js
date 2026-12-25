import { expect, test } from 'vitest'
import { takeLines } from './api.js'

test('complete NDJSON lines become events; a partial line waits for the next chunk', () => {
  const first = takeLines('{"type":"step","step":{"step":"plan"}}\n{"type":"ans')
  expect(first.events).toEqual([{ type: 'step', step: { step: 'plan' } }])
  const second = takeLines(first.rest + 'wer","answer":{}}\n')
  expect(second.events).toEqual([{ type: 'answer', answer: {} }])
  expect(second.rest).toBe('')
})
