import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Cities — Civic Meetings",
  description: "Which cities and towns this instance of Civic Meetings covers.",
};

export default function CitiesPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-3xl font-bold text-brand-navy">Cities</h1>
      <div className="mt-6 space-y-4 text-base text-brand-muted">
        <p>
          Civic Meetings answers questions about the cities and towns whose public meeting
          recordings have been ingested into this instance. Coverage is whatever its operator has
          loaded: the jurisdictions and YouTube channels they imported, and the meetings fetched
          and transcribed from them.
        </p>
        <p>
          The project ships a ready-made Massachusetts example set to start from. This page does
          not list the covered cities.
        </p>
      </div>
    </div>
  );
}
