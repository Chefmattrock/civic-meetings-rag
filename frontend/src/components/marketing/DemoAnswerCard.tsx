import { DEMO_ANSWER } from "@/lib/demoContent";

function SearchIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4 text-slate-400" aria-hidden="true">
      <path fillRule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.452 4.391l3.328 3.329a.75.75 0 1 1-1.06 1.06l-3.329-3.328A7 7 0 0 1 2 9Z" clipRule="evenodd" />
    </svg>
  );
}

function SparkleIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4 text-brand-blue" aria-hidden="true">
      <path d="M10 2 8.5 7.5 3 9l5.5 1.5L10 16l1.5-5.5L17 9l-5.5-1.5L10 2Z" />
    </svg>
  );
}

function QuoteIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4 text-brand-blue" aria-hidden="true">
      <path d="M6.5 5A3.5 3.5 0 0 0 3 8.5V13a1 1 0 0 0 1 1h4.5a1 1 0 0 0 1-1V9a1 1 0 0 0-1-1H5.05A2.5 2.5 0 0 1 6.5 6.5a1 1 0 0 0 0-2ZM15 5a3.5 3.5 0 0 0-3.5 3.5V13a1 1 0 0 0 1 1H17a1 1 0 0 0 1-1V9a1 1 0 0 0-1-1h-3.45A2.5 2.5 0 0 1 15 6.5a1 1 0 0 0 0-2Z" />
    </svg>
  );
}

function YoutubeIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="h-5 w-5 text-red-600" aria-hidden="true">
      <path d="M21.6 7.2s-.21-1.49-.86-2.14c-.82-.86-1.74-.86-2.16-.91C15.62 4 12 4 12 4h-.01s-3.61 0-6.57.15c-.42.05-1.34.05-2.16.91-.65.65-.86 2.14-.86 2.14S2.19 8.94 2.19 10.68v1.63C2.19 14.06 2.4 15.55 2.4 15.55s.21 1.49.86 2.14c.82.86 1.9.83 2.38.92 1.73.17 7.36.22 7.36.22s3.62-.01 6.58-.16c.42-.05 1.34-.05 2.16-.91.65-.65.86-2.14.86-2.14s.21-1.49.21-3.23v-1.63c0-1.74-.21-3.23-.21-3.23ZM9.8 14.65V8.85l5.3 2.9-5.3 2.9Z" />
    </svg>
  );
}

function ChevronIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4 text-slate-400" aria-hidden="true">
      <path fillRule="evenodd" d="M7.21 14.77a.75.75 0 0 1 .02-1.06L11.168 10 7.23 6.29a.75.75 0 1 1 1.04-1.08l4.5 4.25a.75.75 0 0 1 0 1.08l-4.5 4.25a.75.75 0 0 1-1.06-.02Z" clipRule="evenodd" />
    </svg>
  );
}

export function DemoAnswerCard() {
  return (
    <div className="w-full rounded-2xl border border-slate-100 bg-white p-5 shadow-xl">
      <div className="flex items-center gap-2 border-b border-slate-100 pb-3 text-sm text-slate-700">
        <SearchIcon />
        <span className="min-w-0 flex-1">{DEMO_ANSWER.question}</span>
      </div>

      <div className="mt-4">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-brand-blue">
          <SparkleIcon />
          AI Answer
        </div>
        <p className="mt-2 rounded-lg bg-brand-blue-tint p-3 text-sm text-slate-800">
          {DEMO_ANSWER.answer}
        </p>
      </div>

      <div className="mt-4">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-slate-800">
          <QuoteIcon />
          Sourced Quotes
        </div>
        <ul className="mt-2 space-y-3">
          {DEMO_ANSWER.quotes.map((q) => (
            <li key={q.speaker} className="flex items-start justify-between gap-3">
              <p className="min-w-0 flex-1 text-sm text-slate-700">
                &ldquo;{q.quote}&rdquo;
                <span className="mt-1 block text-xs text-slate-500">— {q.speaker}</span>
              </p>
              <div className="flex shrink-0 flex-col items-center gap-1">
                <div
                  className="h-12 w-16 rounded-md bg-[radial-gradient(circle_at_50%_30%,#dbe7fd,#eef4ff)]"
                  aria-hidden="true"
                />
                <span
                  aria-disabled="true"
                  title="Video linking coming soon"
                  className="cursor-not-allowed rounded-full bg-brand-chip px-2 py-0.5 text-[11px] font-medium text-slate-500"
                >
                  ▶ Watch at {q.watchAt}
                </span>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4 flex items-center gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
        <YoutubeIcon />
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-slate-700">{DEMO_ANSWER.sourceLabel}</p>
          <p>
            {DEMO_ANSWER.sourceDate} · Timestamps above ·{" "}
            <span aria-disabled="true" title="Transcript view coming soon" className="cursor-not-allowed underline">
              View transcript
            </span>
          </p>
        </div>
        <ChevronIcon />
      </div>
    </div>
  );
}
