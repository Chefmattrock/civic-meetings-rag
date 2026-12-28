// Static content for the V2 marketing homepage (hero demo card, example
// chips, how-it-works steps). Kept in one typed module so a maintainer can
// swap in real data later without touching component code. The demo card
// content lives in a single typed constant for the same reason.

export interface DemoQuote {
  quote: string;
  speaker: string;
  /** Display label, e.g. "12:43". */
  watchAt: string;
  /**
   * Deep link to the source video at this timestamp. Undefined for now —
   * the pill renders inert until a real video is wired up (plan Q2).
   */
  videoUrlTs?: string;
  /**
   * Anchor into a future sample-chat transcript accordion. Undefined for
   * now — "View transcript" renders inert until that UI exists (plan Q2).
   */
  transcriptAnchor?: string;
}

export interface DemoAnswer {
  question: string;
  answer: string;
  quotes: DemoQuote[];
  sourceLabel: string;
  sourceDate: string;
}

export const DEMO_ANSWER: DemoAnswer = {
  question: "What did the council decide about downtown parking?",
  answer:
    "The city council voted 4-1 to approve a new two-hour parking limit in the downtown district, with changes set to take effect on July 1, 2024.",
  quotes: [
    {
      quote:
        "We believe a two-hour limit will keep spaces available for more residents and support local businesses.",
      speaker: "Mayor Elena Rodriguez",
      watchAt: "12:43",
    },
    {
      quote:
        "This plan strikes a good balance between accessibility and the needs of our downtown businesses.",
      speaker: "Councilmember James Patel",
      watchAt: "48:10",
    },
  ],
  sourceLabel: "City Council Meeting (YouTube)",
  sourceDate: "June 11, 2024",
};

// The mockup's third chip, "Last night's council meeting", has no meaning
// against the corpus, so it's replaced (plan Design section).
export const EXAMPLE_QUESTIONS: string[] = [
  "Affordable housing plan",
  "New park updates",
  "Flock camera contracts",
];

export interface HowItWorksStep {
  title: string;
  description: string;
  example?: string;
  icon: "search" | "document" | "play";
}

export const HOW_IT_WORKS_STEPS: HowItWorksStep[] = [
  {
    title: "Search meetings",
    description: "Ask a question in plain language.",
    example: "What are the plans for the new library?",
    icon: "search",
  },
  {
    title: "Read sourced answers",
    description: "Get a clear answer with quotes from meeting transcripts.",
    icon: "document",
  },
  {
    title: "Jump to the exact moment",
    description: "Click to watch the relevant video moments.",
    icon: "play",
  },
];
