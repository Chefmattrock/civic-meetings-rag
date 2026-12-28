import Link from "next/link";
import { RiverFooterBackground } from "./RiverFooterBackground";

const NAV_LINKS = [
  { href: "/features", label: "Features" },
  { href: "/how-it-works", label: "How it Works" },
  { href: "/cities", label: "Cities" },
  { href: "/about", label: "About" },
];

export function SiteFooter() {
  return (
    <footer className="relative isolate overflow-hidden border-t border-slate-100">
      <RiverFooterBackground />
      <div className="mx-auto flex max-w-6xl flex-col items-center gap-3 px-4 py-16 text-center sm:px-6 sm:py-20">
        {/* From 1152px the middle of the artwork is open sky, so the text sits
            straight on it, above the river. Narrower than that the bridge and
            skyline close in behind the text, so it keeps a white panel. */}
        <div className="w-full max-w-[300px] rounded-2xl bg-white/90 px-6 py-6 shadow-sm backdrop-blur-sm sm:max-w-lg sm:px-10 min-[1152px]:rounded-none min-[1152px]:bg-transparent min-[1152px]:shadow-none min-[1152px]:backdrop-blur-none">
          <span className="text-base font-bold text-brand-navy">Civic Meetings</span>
          <nav
            aria-label="Footer"
            className="mt-3 flex flex-wrap justify-center gap-x-5 gap-y-2 text-sm text-slate-600"
          >
            {NAV_LINKS.map((link) => (
              <Link key={link.href} href={link.href} className="min-h-11 px-1 py-2 hover:text-brand-navy">
                {link.label}
              </Link>
            ))}
          </nav>
          <p className="mt-3 text-xs text-slate-500">
            &copy; 2026{" "}
            <a
              href="https://martechmatthew.com"
              target="_blank"
              rel="noopener noreferrer"
              className="underline underline-offset-2 hover:text-brand-navy"
            >
              martechmatthew
            </a>
          </p>
        </div>
      </div>
    </footer>
  );
}
