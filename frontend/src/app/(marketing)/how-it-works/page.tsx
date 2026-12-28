import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "How it Works — Civic Meetings",
  description: "From a question to the full context, in three steps.",
};

const STEPS = [
  {
    title: "Search meetings",
    body: "Ask a question the way you'd ask a person — no special search syntax needed. Civic Meetings searches across every transcribed local government video it has indexed to find the parts that are relevant to what you asked.",
  },
  {
    title: "Read sourced answers",
    body: "You get a clear, synthesized answer along with the direct quotes it's based on, each attributed to the speaker who said it. Nothing is presented without a quote you can check against the source.",
  },
  {
    title: "Jump to the exact moment",
    body: "Every quote links to the moment in the video where it was said, so you can watch the full context for yourself instead of taking the summary on faith.",
  },
];

export default function HowItWorksPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-3xl font-bold text-brand-navy">How it Works</h1>
      <ol className="mt-8 space-y-8">
        {STEPS.map((step, i) => (
          <li key={step.title}>
            <h2 className="text-lg font-semibold text-brand-navy">
              {i + 1}. {step.title}
            </h2>
            <p className="mt-2 text-base text-brand-muted">{step.body}</p>
          </li>
        ))}
      </ol>
      <p className="mt-10 text-sm text-slate-500">
        Transcripts come from YouTube captions where available, and from local transcription
        (whisper.cpp) for videos that don&rsquo;t have captions — so coverage isn&rsquo;t limited
        to meetings that happen to have captioning turned on.
      </p>
    </div>
  );
}
