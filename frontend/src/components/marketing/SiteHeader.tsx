import Link from "next/link";

const NAV_LINKS = [
  { href: "/features", label: "Features" },
  { href: "/how-it-works", label: "How it Works" },
  { href: "/cities", label: "Cities" },
  { href: "/about", label: "About" },
];

function BuildingIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 24 24"
      fill="currentColor"
      className="h-7 w-7 text-brand-blue"
      aria-hidden="true"
    >
      <path d="M12 2 3 7v2h18V7l-9-5Zm-7 9v9h4v-7h6v7h4v-9H5Z" />
    </svg>
  );
}

export function SiteHeader() {
  return (
    <header className="border-b border-slate-100 bg-white">
      <div className="flex flex-col gap-3 px-[var(--site-gutter)] py-4 md:flex-row md:items-center md:justify-between">
        {/* Below md this row (logo + button) renders as-is, with nav
            stacked below it (outer container is flex-col). At md and up,
            `contents` dissolves this wrapper so logo and button rejoin the
            outer row as siblings of nav; `order` then places them in the
            visual order logo, nav, button on a single line. The nav's auto
            right margin keeps it beside the logo, leaving the gap before the
            button free for the homepage hero's flag. */}
        <div className="flex items-center justify-between gap-4 md:contents">
          <Link href="/" className="flex items-center gap-2">
            <BuildingIcon />
            <span className="text-lg font-bold text-brand-navy">Civic Meetings</span>
          </Link>

          <Link
            href="/chat"
            className="flex min-h-11 items-center rounded-full bg-brand-blue px-5 py-2 text-sm font-semibold text-white hover:bg-brand-blue-dark md:order-3"
          >
            Get Started
          </Link>
        </div>

        <nav
          aria-label="Primary"
          className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm font-medium text-slate-600 md:order-2 md:ml-6 md:mr-auto"
        >
          {NAV_LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="flex min-h-11 items-center px-1 hover:text-brand-navy"
            >
              {link.label}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  );
}
