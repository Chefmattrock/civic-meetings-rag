import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "About — Civic Meetings",
  description: "Why Civic Meetings exists and where the project stands today.",
};

export default function AboutPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-3xl font-bold text-brand-navy">About</h1>
      <div className="mt-6 space-y-4 text-base text-brand-muted">
        <p>
          Local government meetings decide things that affect people&rsquo;s daily lives — zoning,
          parking, schools, public safety — but the recordings are long, rarely indexed, and easy
          to miss. Civic Meetings exists to make that record searchable, so anyone can find out
          what was actually said and decided without watching hours of video.
        </p>
        <p>
          Civic Meetings is open-source software, and each instance covers the cities and towns
          its operator has ingested. Expect rough edges: some meetings aren&rsquo;t indexed yet,
          and the interface and coverage are both actively evolving.
        </p>
      </div>
    </div>
  );
}
