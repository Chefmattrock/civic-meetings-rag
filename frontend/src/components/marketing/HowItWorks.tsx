import { HOW_IT_WORKS_STEPS, type HowItWorksStep } from "@/lib/demoContent";
import { IllustrationSlot } from "./IllustrationSlot";

function SearchIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-6 w-6 text-brand-blue" aria-hidden="true">
      <path fillRule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.452 4.391l3.328 3.329a.75.75 0 1 1-1.06 1.06l-3.329-3.328A7 7 0 0 1 2 9Z" clipRule="evenodd" />
    </svg>
  );
}

function DocumentIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-6 w-6 text-brand-blue" aria-hidden="true">
      <path fillRule="evenodd" d="M4 2a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.914a2 2 0 0 0-.586-1.414l-3.914-3.914A2 2 0 0 0 12.086 2H4Zm2 9a1 1 0 1 0 0 2h6a1 1 0 1 0 0-2H6Zm0 4a1 1 0 1 0 0 2h4a1 1 0 1 0 0-2H6Z" clipRule="evenodd" />
    </svg>
  );
}

function PlayIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="h-6 w-6 text-brand-blue" aria-hidden="true">
      <path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM8.404 7.304a.75.75 0 0 1 .762.006l4.5 2.7a.75.75 0 0 1 0 1.28l-4.5 2.7A.75.75 0 0 1 8 13.35V8.65a.75.75 0 0 1 .404-.646Z" clipRule="evenodd" />
    </svg>
  );
}

const ICONS: Record<HowItWorksStep["icon"], () => React.JSX.Element> = {
  search: SearchIcon,
  document: DocumentIcon,
  play: PlayIcon,
};

export function HowItWorks() {
  return (
    // `isolate` keeps the background inside this section's own stacking
    // context, so the hero's demo card, which hangs down into the top of this
    // section, paints over it and the hero illustration does not.
    <section className="relative isolate overflow-hidden">
      <div className="absolute inset-0 -z-10">
        <IllustrationSlot aspectRatio="21 / 9" variant="banner" className="h-full rounded-none" />
      </div>

      <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
        <div className="text-center">
          <h2 className="text-2xl font-bold text-brand-navy sm:text-3xl">How it works</h2>
          <p className="mt-2 text-slate-600">
            From a question to the full context — in three simple steps.
          </p>
        </div>

        {/* Icon beside the copy rather than above it, to keep the section
            short. One column until there is room for three side by side. */}
        <div className="mx-auto mt-10 grid max-w-md grid-cols-1 gap-x-8 gap-y-6 md:max-w-none md:grid-cols-3">
          {HOW_IT_WORKS_STEPS.map((step) => {
            const Icon = ICONS[step.icon];
            return (
              <div key={step.title} className="flex items-start gap-4">
                <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-brand-blue-tint">
                  <Icon />
                </div>
                <div className="min-w-0">
                  <h3 className="font-semibold text-brand-navy">{step.title}</h3>
                  <p className="mt-1 text-sm text-slate-600">{step.description}</p>
                  {step.example ? (
                    <p className="mt-1 text-sm italic text-slate-500">&ldquo;{step.example}&rdquo;</p>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
