import type { Citation } from "@/lib/api";

const YOUTUBE_ID_PATTERN = /[?&]v=([\w-]{11})/;

function youtubeThumbnailUrl(citation: Citation): string | null {
  const source = citation.video_url_ts || citation.video_url;
  const match = source ? YOUTUBE_ID_PATTERN.exec(source) : null;
  return match ? `https://img.youtube.com/vi/${match[1]}/default.jpg` : null;
}

export function CitationCard({ citation, id }: { citation: Citation; id?: string }) {
  const watchUrl = citation.video_url_ts || citation.video_url || citation.channel_url;
  const label = [citation.city, citation.state].filter(Boolean).join(", ");
  const thumbnailUrl = youtubeThumbnailUrl(citation);

  return (
    <div id={id} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="font-medium text-slate-900">
          {label}
          {citation.government_body ? (
            <span className="ml-2 text-xs font-normal text-slate-500">
              {citation.government_body.replace(/_/g, " ")}
            </span>
          ) : null}
        </div>
        {citation.timestamp ? (
          <span className="shrink-0 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-xs text-slate-600">
            {citation.timestamp}
          </span>
        ) : null}
      </div>

      {citation.video_title ? (
        <div className="mt-0.5 text-xs text-slate-500">{citation.video_title}</div>
      ) : null}

      {citation.excerpt ? (
        <p className="mt-2 italic text-slate-600">&ldquo;{citation.excerpt}&rdquo;</p>
      ) : null}

      <div className="mt-2 flex flex-wrap items-end gap-3">
        {watchUrl ? (
          <a
            href={watchUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 font-medium text-blue-700 hover:underline"
          >
            {thumbnailUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={thumbnailUrl}
                alt=""
                className="max-h-[30px] w-auto rounded-sm"
              />
            ) : null}
            Watch{citation.timestamp ? ` at ${citation.timestamp}` : ""}
          </a>
        ) : null}
        {citation.channel_url ? (
          <a
            href={citation.channel_url}
            target="_blank"
            rel="noreferrer"
            className="text-slate-500 hover:underline"
          >
            Visit channel
          </a>
        ) : null}
      </div>
    </div>
  );
}
