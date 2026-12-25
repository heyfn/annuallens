// The cited report page, beside the answer on wide screens and full screen on narrow ones.
// The browser's own PDF viewer does the rendering; #page=N opens it at the cited page.
import { useEffect, useRef } from 'react'
import { CompanyBadge } from './Company.jsx'
import { CloseIcon, ExternalIcon } from './icons.jsx'

export default function PdfPanel({ doc, onClose }) {
  const closeButton = useRef(null)

  useEffect(() => {
    closeButton.current?.focus()
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [doc, onClose])

  return (
    <aside
      aria-label="Report page"
      className="fixed inset-0 z-40 flex flex-col bg-surface lg:sticky lg:top-6 lg:z-auto lg:my-6 lg:h-[calc(100vh-3rem)] lg:overflow-hidden lg:rounded-xl lg:border lg:border-line lg:shadow-sm"
    >
      <div className="flex items-center gap-2 border-b border-line px-3 py-2">
        <CompanyBadge company={doc.company}>
          {doc.company} {doc.fiscal_year}
        </CompanyBadge>
        <span className="tabular min-w-0 truncate text-sm">
          {doc.label.replace(`${doc.company} ${doc.fiscal_year}, `, '')}
          <span className="text-muted"> · PDF page {doc.pdf_page}</span>
        </span>
        <div className="ml-auto flex items-center gap-1">
          <a
            href={doc.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-md px-2.5 text-sm font-medium text-muted hover:bg-surface-2 hover:text-ink"
          >
            <ExternalIcon />
            <span className="hidden sm:inline">Open in new tab</span>
            <span className="sm:hidden">New tab</span>
          </a>
          <button
            ref={closeButton}
            type="button"
            onClick={onClose}
            aria-label="Close the report page"
            className="inline-flex h-9 w-9 items-center justify-center rounded-md text-muted hover:bg-surface-2 hover:text-ink"
          >
            <CloseIcon className="h-5 w-5" />
          </button>
        </div>
      </div>
      {/* Phone browsers often won't render a PDF inside a page, and that can't be detected. */}
      <p className="border-b border-line bg-surface-2 px-3 py-2 text-xs text-muted lg:hidden">
        Page not showing? Use <span className="font-semibold">New tab</span> to open the report at page {doc.pdf_page}.
      </p>
      {/* key: a new citation reloads the viewer (changing only #page is ignored by some viewers) */}
      <iframe key={doc.url} src={doc.url} title={`${doc.label}, PDF page ${doc.pdf_page}`} className="w-full flex-1 bg-surface-2" />
    </aside>
  )
}
