import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Features — Civic Meetings",
  description: "What a Civic Meetings answer contains, and where the evidence comes from.",
};

export default function FeaturesPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-3xl font-bold text-brand-navy">Features</h1>
      <div className="mt-6 space-y-4 text-base text-brand-muted">
        <p>
          Ask a question in plain language and get a synthesized answer, not just a list of
          links. Every answer comes with sourced quotes pulled directly from the meeting
          transcript, so you can see exactly what was said and by whom before you trust it.
        </p>
        <p>
          Each quote is anchored to a timestamped video link, so you can jump straight to the
          moment in the recording where it happened. Sources are always public meeting videos —
          city council sessions, board meetings, and other local government proceedings — so
          every answer traces back to a video anyone can watch.
        </p>
      </div>
    </div>
  );
}
