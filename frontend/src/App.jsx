import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, getInfo, getReports, getStatus } from './api.js'
import AnswerCard from './components/AnswerCard.jsx'
import HowItWorks from './components/HowItWorks.jsx'
import PdfPanel from './components/PdfPanel.jsx'
import { MoonIcon, SunIcon } from './components/icons.jsx'
import Stats from './components/Stats.jsx'
import ReportPills, { reportKey } from './components/ReportPills.jsx'
import Steps from './components/Steps.jsx'
import WorkCard from './components/WorkCard.jsx'
import { answerAsText, readShareParams, shareUrl } from './share.js'

const MODE_BANNER = {
  fake: 'Demo mode: every question gets the same canned answer; nothing is retrieved or generated.',
  offline: 'Offline mode: only answers already in the cache are shown.',
}

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  return (
    <button
      type="button"
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
      title={dark ? 'Light theme' : 'Dark theme'}
      onClick={() => {
        const next = !dark
        document.documentElement.classList.toggle('dark', next)
        try {
          localStorage.setItem('annuallens-theme', next ? 'dark' : 'light')
        } catch {
          // storage blocked: the choice lasts this visit only
        }
        setDark(next)
      }}
      className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-line text-muted hover:bg-surface-2 hover:text-ink"
    >
      {dark ? <SunIcon className="h-5 w-5" /> : <MoonIcon className="h-5 w-5" />}
    </button>
  )
}

export default function App() {
  const [reports, setReports] = useState([])
  const [info, setInfo] = useState(null)
  const [mode, setMode] = useState('live')
  const [selected, setSelected] = useState(new Set())
  const [question, setQuestion] = useState('')
  const [asked, setAsked] = useState('')
  const [running, setRunning] = useState(false)
  const [steps, setSteps] = useState([])
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false) // reports loaded
  const [modelsReady, setModelsReady] = useState(false) // the API has loaded its models
  const [viewer, setViewer] = useState(null) // the citation shown in the PDF panel
  const closeViewer = useCallback(() => setViewer(null), [])
  const abort = useRef(null)
  const shared = useRef(readShareParams(window.location.search))

  useEffect(() => {
    getReports()
      .then((body) => {
        setReports(body.reports)
        setMode(body.mode)
        const keys = body.reports.map(reportKey)
        const wanted = shared.current.reports
        setSelected(new Set(wanted ? keys.filter((k) => wanted.has(k)) : keys))
        setReady(true)
      })
      .catch((e) => setError(`Can't reach the backend: ${e.message}`))
    getInfo().then(setInfo).catch(() => {})
  }, [])

  // The API loads its models in the background at start-up; poll until it says ready.
  useEffect(() => {
    let timer
    const poll = () =>
      getStatus()
        .then((s) => {
          if (s.ready) setModelsReady(true)
          else if (s.error) setError(`The models failed to load: ${s.error}`)
          else timer = setTimeout(poll, 1000)
        })
        .catch(() => (timer = setTimeout(poll, 2000)))
    poll()
    return () => clearTimeout(timer)
  }, [])
  const canAsk = ready && modelsReady

  // A shared link (?q=...) asks its question once the reports and models are ready.
  useEffect(() => {
    if (canAsk && shared.current.question) {
      const q = shared.current.question
      shared.current.question = ''
      submit(q)
    }
  }, [canAsk]) // eslint-disable-line react-hooks/exhaustive-deps

  // null = all reports: the same agent prompt as the eval, so cached answers are reused
  const chosenReports = () =>
    selected.size === reports.length ? null : reports.filter((r) => selected.has(reportKey(r)))

  async function submit(text = question) {
    const q = text.trim()
    if (!q || running || !selected.size || !canAsk) return
    setQuestion(q)
    setAsked(q)
    setSteps([])
    setAnswer(null)
    setError('')
    setRunning(true)
    abort.current = new AbortController()
    try {
      await ask(
        q,
        chosenReports(),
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
        <div role="status" className="bg-banner px-4 py-2 text-center text-sm text-banner-ink">
          {MODE_BANNER[mode]}
        </div>
      )}

      <header className="border-b border-line bg-surface">
        <div
          className={`mx-auto flex items-center justify-between gap-4 px-4 py-4 sm:px-6 ${viewer ? 'max-w-[112rem]' : 'max-w-5xl'}`}
        >
          <div className="min-w-0">
            <h1 className="text-xl font-bold tracking-tight">
              Annual<span className="text-accent">Lens</span>
            </h1>
            <p className="text-sm text-muted">Ask about Indian IT annual reports. Every number cites its page.</p>
          </div>
          <ThemeToggle />
        </div>
      </header>

      <div
        className={`mx-auto px-4 sm:px-6 ${
          viewer ? 'max-w-[112rem] lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:gap-6' : 'max-w-5xl'
        }`}
      >
      <main className="@container min-w-0 space-y-6 py-6 sm:py-8">
        <div className="space-y-3">
          <Stats info={info} />
          <HowItWorks />
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
          className="space-y-4 rounded-xl border border-line bg-surface p-4 shadow-sm sm:p-5"
        >
          <label htmlFor="question" className="sr-only">
            Question
          </label>
          <textarea
            id="question"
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
            placeholder="Ask about revenue, margins, EPS, headcount, risks…"
            className="max-h-48 min-h-14 w-full resize-none rounded-lg border border-line bg-bg px-4 py-3 [field-sizing:content] text-base outline-none placeholder:text-muted focus:border-accent"
          />
          <ReportPills reports={reports} selected={selected} onChange={setSelected} disabled={running} />
          <div className="flex flex-wrap items-center gap-3">
            {running ? (
              <button
                type="button"
                onClick={() => abort.current?.abort()}
                className="min-h-10 rounded-lg border border-line px-5 text-sm font-semibold hover:bg-surface-2"
              >
                Stop
              </button>
            ) : (
              <button
                type="submit"
                disabled={!canAsk || !question.trim() || !selected.size}
                className="min-h-10 rounded-lg bg-button px-5 text-sm font-semibold text-button-ink hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Ask
              </button>
            )}
            {ready && !modelsReady && (
              <span role="status" className="flex items-center gap-2 text-sm text-muted">
                <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-accent" />
                Loading models… (about 25 s after the server starts)
              </span>
            )}
            {ready && !selected.size && <span className="text-sm text-muted">Select at least one report.</span>}
          </div>
          {info?.examples?.length > 0 && (
            <div className="border-t border-line pt-4">
              <p className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">Try</p>
              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                {info.examples.map((ex) => (
                  <button
                    key={ex.id}
                    type="button"
                    disabled={running || !canAsk}
                    onClick={() => submit(ex.question)}
                    className="rounded-lg border border-line px-3 py-2 text-left text-sm text-ink hover:border-accent hover:bg-accent-soft hover:text-accent-soft-ink disabled:opacity-50"
                  >
                    {ex.question}
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>

        {error && (
          <div role="alert" className="rounded-xl bg-error p-4 text-sm text-error-ink">
            {error}
          </div>
        )}
        {answer && (
          <AnswerCard
            answer={answer}
            copyText={() => answerAsText(asked, answer)}
            shareLink={() => shareUrl(window.location.href, asked, chosenReports())}
            onCite={setViewer}
          />
        )}
        {answer && !answer.not_found && <WorkCard steps={steps} sources={answer.sources} onCite={setViewer} />}
        <Steps steps={steps} sources={answer?.sources ?? []} running={running} />
      </main>
      {viewer && <PdfPanel doc={viewer} onClose={closeViewer} />}
      </div>
    </div>
  )
}
