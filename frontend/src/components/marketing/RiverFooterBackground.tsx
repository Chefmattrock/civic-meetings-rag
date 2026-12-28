import Image from "next/image";

/**
 * The footer's background: two source images (a bridge scene anchored to
 * its left edge, a skyline scene anchored to its right edge, each fading
 * into a plain sky/water gradient toward its other edge) are split 50/50
 * and object-fit: cover'd so the bridge and skyline stay pinned to the
 * viewport's edges while the plain-water middle of each image meets its
 * counterpart at the center. Because that middle band is a smooth,
 * near-uniform gradient in both source images, the 50/50 seam reads as one
 * continuous river at any viewport width rather than two distinct images.
 */
// Approximate sky-to-water gradient sampled from both source images, shown
// only in the thin crossfade seam where the two images overlap and fade
// into each other — it never needs to match exactly, just be close in tone.
const BACKDROP_GRADIENT =
  "linear-gradient(to bottom, #eef5fc 0%, #dfeef8 40%, #b9d7ec 55%, #8ebbdd 100%)";

export function RiverFooterBackground() {
  return (
    <div
      className="absolute inset-0 -z-10 overflow-hidden"
      style={{ background: BACKDROP_GRADIENT }}
      aria-hidden="true"
    >
      <div
        className="absolute inset-y-0 left-0 w-[58%]"
        style={{
          maskImage: "linear-gradient(to right, black 0%, black 82%, transparent 100%)",
          WebkitMaskImage: "linear-gradient(to right, black 0%, black 82%, transparent 100%)",
        }}
      >
        <Image
          src="/illustrations/river-left-boston-v2.png"
          alt=""
          fill
          sizes="58vw"
          className="object-cover"
          style={{ objectPosition: "left 55%" }}
          priority={false}
        />
      </div>
      <div
        className="absolute inset-y-0 right-0 w-[58%]"
        style={{
          maskImage: "linear-gradient(to left, black 0%, black 82%, transparent 100%)",
          WebkitMaskImage: "linear-gradient(to left, black 0%, black 82%, transparent 100%)",
        }}
      >
        <Image
          src="/illustrations/river-right-boston-v2.png"
          alt=""
          fill
          sizes="58vw"
          className="object-cover"
          style={{ objectPosition: "right 55%" }}
          priority={false}
        />
      </div>
    </div>
  );
}
