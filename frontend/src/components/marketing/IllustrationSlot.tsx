import Image from "next/image";

interface IllustrationSlotProps {
  /** Aspect ratio as a CSS value, e.g. "4 / 3" or "21 / 9". */
  aspectRatio: string;
  /** Real artwork, once supplied under frontend/public/illustrations/. */
  src?: string;
  /** Accessible description; omit (or leave undefined) for a purely decorative slot. */
  alt?: string;
  className?: string;
  /** Visual variant of the placeholder gradient. */
  variant?: "hero" | "banner";
}

/**
 * Reserves space for an illustration that doesn't exist yet. See
 * frontend/public/illustrations/README.md for expected file names,
 * dimensions, and style guidance.
 *
 * The box's aspect ratio and occupied area are identical with or without
 * `src` — the image is `object-fit: cover` inside the same container — so
 * dropping in real art later cannot shift surrounding layout.
 */
export function IllustrationSlot({
  aspectRatio,
  src,
  alt,
  className = "",
  variant = "hero",
}: IllustrationSlotProps) {
  const gradient =
    variant === "hero"
      ? "bg-[radial-gradient(circle_at_30%_20%,#dbe7fd_0%,#eef4ff_45%,#f3f8ff_100%)]"
      : "bg-[radial-gradient(circle_at_50%_0%,#dff0e3_0%,#eaf1fe_50%,#f6faff_100%)]";

  return (
    <div
      className={`relative w-full overflow-hidden rounded-2xl ${gradient} ${className}`}
      style={{ aspectRatio }}
      aria-hidden={alt ? undefined : true}
      role={alt ? "img" : undefined}
      aria-label={alt}
    >
      {src ? (
        <Image
          src={src}
          alt={alt ?? ""}
          fill
          sizes="(min-width: 1024px) 50vw, 100vw"
          className="object-cover"
        />
      ) : null}
    </div>
  );
}
