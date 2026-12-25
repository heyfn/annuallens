// Every text colour on every background it is used on meets WCAG AA (4.5:1), in both themes.
import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'

const css = readFileSync(new URL('./index.css', import.meta.url), 'utf8')

function tokens(selector) {
  const block = css.match(new RegExp(`${selector.replace('.', '\\.')}\\s*\\{([^}]*)\\}`))[1]
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/gi)].map((m) => [m[1], m[2]]))
}

function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

// [text token, background tokens it appears on]
const PAIRS = [
  ['ink', ['bg', 'surface', 'surface-2']],
  ['muted', ['bg', 'surface', 'surface-2']],
  ['accent', ['bg', 'surface', 'surface-2']],
  ['accent-soft-ink', ['accent-soft']],
  ['button-ink', ['button']],
  ['note-ink', ['note']],
  ['error-ink', ['error']],
  ['banner-ink', ['banner']],
  ['infosys-ink', ['infosys']],
  ['tcs-ink', ['tcs']],
  ['wipro-ink', ['wipro']],
]

test('contrast formula matches known values', () => {
  expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5)
  expect(contrast('#767676', '#ffffff')).toBeCloseTo(4.54, 2)
})

for (const theme of [':root', '.dark']) {
  test(`${theme}: all text meets 4.5:1`, () => {
    const t = tokens(theme)
    const failures = []
    for (const [fg, bgs] of PAIRS) {
      for (const bg of bgs) {
        const ratio = contrast(t[fg], t[bg])
        if (ratio < 4.5) failures.push(`${fg} on ${bg}: ${ratio.toFixed(2)}`)
      }
    }
    expect(failures).toEqual([])
  })
}
