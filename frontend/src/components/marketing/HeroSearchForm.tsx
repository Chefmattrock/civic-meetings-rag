"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { EXAMPLE_QUESTIONS } from "@/lib/demoContent";

function SearchIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 20 20"
      fill="currentColor"
      className="h-5 w-5 text-slate-400"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.452 4.391l3.328 3.329a.75.75 0 1 1-1.06 1.06l-3.329-3.328A7 7 0 0 1 2 9Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

function ArrowIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 20 20"
      fill="currentColor"
      className="h-5 w-5"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        d="M2 10a.75.75 0 0 1 .75-.75h11.638L10.23 5.29a.75.75 0 1 1 1.04-1.08l5.5 5.25a.75.75 0 0 1 0 1.08l-5.5 5.25a.75.75 0 1 1-1.04-1.08l4.158-3.96H2.75A.75.75 0 0 1 2 10Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

export function HeroSearchForm() {
  const router = useRouter();
  const [value, setValue] = useState("");

  const submitQuestion = (question: string) => {
    const trimmed = question.trim();
    if (!trimmed) return;
    router.push(`/chat?q=${encodeURIComponent(trimmed)}`);
  };

  return (
    <div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submitQuestion(value);
        }}
        className="flex items-center gap-2 rounded-full border border-slate-200 bg-white px-4 py-2 shadow-sm"
      >
        <SearchIcon />
        <label htmlFor="hero-question" className="sr-only">
          Ask a question about your local government meetings
        </label>
        <input
          id="hero-question"
          type="text"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="What did the council decide about downtown parking?"
          className="min-w-0 flex-1 border-none bg-transparent py-2 text-sm text-slate-800 placeholder:text-slate-400 focus:outline-none"
        />
        <button
          type="submit"
          aria-label="Ask"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-blue text-white hover:bg-brand-blue-dark"
        >
          <ArrowIcon />
        </button>
      </form>

      <div className="mt-4 flex flex-wrap items-center gap-2 text-sm">
        <span className="text-slate-500">Try another example:</span>
        {EXAMPLE_QUESTIONS.map((question) => (
          <button
            key={question}
            type="button"
            onClick={() => submitQuestion(question)}
            className="min-h-11 rounded-full bg-brand-chip px-4 py-2 text-slate-700 hover:bg-slate-200"
          >
            {question}
          </button>
        ))}
      </div>
    </div>
  );
}
