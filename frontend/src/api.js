// Talks to the FastAPI backend (api/app.py). /api/ask answers with NDJSON: one JSON event per line.

// Complete lines -> events; the unfinished tail is kept for the next chunk.
export function takeLines(buffer) {
  const lines = buffer.split('\n')
  const rest = lines.pop()
  return { events: lines.filter((line) => line.trim()).map((line) => JSON.parse(line)), rest }
}

async function failure(response) {
  let detail
  try {
    detail = (await response.json()).detail
  } catch {
    // not JSON
  }
  if (Array.isArray(detail)) detail = detail[0]?.msg // FastAPI validation errors
  return new Error(typeof detail === 'string' ? detail : `Request failed (HTTP ${response.status})`)
}

export async function getReports() {
  const response = await fetch('/api/reports')
  if (!response.ok) throw await failure(response)
  return response.json()
}

export async function getStatus() {
  const response = await fetch('/api/status')
  if (!response.ok) throw await failure(response)
  return response.json()
}

export async function getInfo() {
  const response = await fetch('/api/info')
  if (!response.ok) throw await failure(response)
  return response.json()
}

// reports: [{company, fiscal_year}] or null for all. onEvent gets each {type, ...} event.
export async function ask(question, reports, onEvent, signal) {
  const response = await fetch('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, reports }),
    signal,
  })
  if (!response.ok) throw await failure(response)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    const { events, rest } = takeLines(buffer + decoder.decode(value, { stream: true }))
    buffer = rest
    events.forEach(onEvent)
  }
  takeLines(buffer + decoder.decode() + '\n').events.forEach(onEvent)
}
