import { useEffect, useRef, useState } from 'react'
import { ask, getReports } from './api.js'
import AnswerCard from './components/AnswerCard.jsx'
import ReportPicker, { reportKey } from './components/ReportPicker.jsx'
import Steps from './components/Steps.jsx'

const EXAMPLES = [
  "How did TCS's operating margin change from FY24 to FY25?",
  'Compare employee attrition at Infosys and Wipro in FY24.',
  "Which risk factors did Wipro add in FY25 that weren't in FY24?",
]

const MODE_BANNER = {
  fake: 'Fake LLM mode: every question gets the same canned demo answer. Its figures and pages are made up.',
  offline: 'Offline mode: only answers already in the LLM cache are shown; anything else fails.',
}

export default function App() {
  const [reports, setReports] = useState([])
  const [mode, setMode] = useState('live')
  const [selected, setSelected] = useState(new Set())
  const [question, setQuestion] = useState('')
  const [running, setRunning] = useState(false)
  const [steps, setSteps] = useState([])
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const abort = useRef(null)
  const asked = useRef(false)

  // ?q=... asks that question on load (shareable links, demo recordings)
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get('q')
    if (ready && q && !asked.current) {
      asked.current = true
      submit(q)
    }
  }, [ready]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    getReports()
      .then((body) => {
        setReports(body.reports)
        setMode(body.mode)
        setSelected(new Set(body.reports.map(reportKey)))
        setReady(true)
      })
      .catch((e) => setError(`Can't reach the backend: ${e.message}`))
  }, [])

  async function submit(text = question) {
    const q = text.trim()
    if (!q || running || !selected.size) return
    setQuestion(q)
    setSteps([])
    setAnswer(null)
    setError('')
    setRunning(true)
    abort.current = new AbortController()
    // null = all reports: the same agent prompt as the eval, so cached answers are reused
    const chosen = selected.size === reports.length ? null : reports.filter((r) => selected.has(reportKey(r)))
    try {
      await ask(
        q,
        chosen,
        (event) => {
          if (event.type === 'step') setSteps((s) => [...s, event.step])
          else if (event.type === 'answer') setAnswer(event.answer)
          else if (event.type === 'error') setError(event.message)
        },
        abort.current.signal,
      )
    } catch (e) {
      if (e.name !== 'AbortError') setError(e.message)
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="min-h-screen">
      {MODE_BANNER[mode] && (
        <div className="bg-amber-100 px-4 py-2 text-center text-sm text-amber-900">{MODE_BANNER[mode]}</div>
      )}
      <header className="border-b border-stone-200 bg-white">
        <div className="mx-auto max-w-6xl px-6 py-5">
          <h1 className="text-xl font-semibold tracking-tight">AnnualLens</h1>
          <p className="text-sm text-stone-500">
            Questions answered from Indian IT companies' annual reports, with a page citation for every number.
          </p>
        </div>
      </header>

      <main className="mx-auto grid max-w-6xl gap-8 px-6 py-8 md:grid-cols-[180px_1fr]">
        <aside>
          <ReportPicker reports={reports} selected={selected} onChange={setSelected} disabled={running} />
        </aside>

        <div className="min-w-0 space-y-6">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              submit()
            }}
            className="space-y-3"
          >
            <textarea
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  submit()
                }
              }}
              rows={2}
              maxLength={500}
              placeholder="Ask about revenue, margins, attrition, risks…"
              className="w-full resize-none rounded-lg border border-stone-300 bg-white px-4 py-3 shadow-sm outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20"
            />
            <div className="flex flex-wrap items-center gap-2">
              {running ? (
                <button
                  type="button"
                  onClick={() => abort.current?.abort()}
                  className="rounded-md border border-stone-300 px-4 py-2 text-sm font-medium hover:bg-stone-100"
                >
                  Stop
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!ready || !question.trim() || !selected.size}
                  className="rounded-md bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:bg-stone-300"
                >
                  Ask
                </button>
              )}
              {ready && !selected.size && <span className="text-sm text-stone-500">Select at least one report.</span>}
            </div>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((ex) => (
                <button
                  key={ex}
                  type="button"
                  disabled={running}
                  onClick={() => submit(ex)}
                  className="rounded-full border border-stone-200 bg-white px-3 py-1 text-left text-xs text-stone-600 hover:border-teal-600 hover:text-teal-800 disabled:opacity-50"
                >
                  {ex}
                </button>
              ))}
            </div>
          </form>

          {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>}
          {answer && <AnswerCard answer={answer} />}
          <Steps steps={steps} sources={answer?.sources ?? []} running={running} />
        </div>
      </main>
    </div>
  )
}
