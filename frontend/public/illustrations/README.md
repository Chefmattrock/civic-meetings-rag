# Illustrations

Real artwork landed 2026-09-14, as a follow-up to the original
placeholder-only MVP scope.

## Hero: `city-hall-hero-sky-fix2.png`

Used by the Hero section (`frontend/src/components/marketing/Hero.tsx`,
styled in `Hero.module.css`). 1672×941 RGBA with a transparent cut-out: the
sky is trimmed along a diagonal cloud line at the upper left, and a
lower-left indent is cut away beneath the bench.

From 1152px up, the image is floated right and the layout is built around
that outline:

- The headline and paragraph wrap along the cloud line with `shape-outside`
  (a polygon traced from the image's alpha channel), so the headline's first
  line runs out over the woman on the bench.
- The float's box ends at the bottom of the bench strip, so the search bar
  `clear`s it and sits in the lower-left indent, under the bench.
- The flag pokes up over the site header. `SiteHeader` keeps its nav beside
  the logo to leave that gap free, and `--site-gutter` (`globals.css`) keeps
  "Get Started" clear of it.
- The `DemoAnswerCard` overlays the building's lower half, starting below
  the pediment and the "City Hall" lettering so those stay visible. Its
  bottom edge hangs `--card-overlap` into the "How it works" section's
  background.

Every length in that layout is a multiple of `--u`, the on-screen size of
one source pixel, so the numbers in `Hero.module.css` are image coordinates.
**If the artwork is replaced, re-trace the polygon and re-check those
coordinates** (flag, bench strip, indent, steps) — they are specific to this
file.

Below 1152px the hero stacks (copy, image, card overlapping the lawn), and
below the `sm` breakpoint the image is hidden and only the card shows.

`city-hall-hero.png` is the earlier version and is no longer referenced.

## Footer: `river-left-boston-v2.png` + `river-right-boston-v2.png`

Used by `frontend/src/components/marketing/RiverFooterBackground.tsx`,
composited into the `SiteFooter`. Each source image (2048×768) has a
landmark near one edge — a bridge (left image) or the skyline (right
image) — fading into a plain sky/water gradient toward its other edge.

The two images are split into left/right halves (58% width each, so they
overlap slightly in the middle) with `object-fit: cover` anchoring the
landmark to its outer edge (`object-position: left 55%` / `right 55%`).
Each half is masked with a linear-gradient fading to transparent over its
inner ~18%, and a sampled sky/water CSS gradient sits behind both as a
backdrop — so at any viewport width, the two images crossfade into a single
continuous river scene at the seam instead of showing a hard cut, while the
bridge and skyline stay pinned to the left/right edges of the screen.

From 1152px up the footer text sits directly on the open sky in the middle
of the scene, above the river. Below that the bridge and skyline close in
behind it, so the text keeps a white card (512px wide, or capped at `300px`
at phone widths so a sliver of the illustration is still visible on both
sides).

## Guidance for future assets

- Match the style of `V2-civic-meetings-homepage.png` (repo root) and the
  two files above: soft, rounded, editorial-illustration style with a light
  sky/water palette, so future additions (e.g. real quote thumbnails in
  `DemoAnswerCard`) blend in.
- If either river image is replaced, keep the same "landmark near one edge,
  plain gradient toward the other" structure — `RiverFooterBackground`'s
  crossfade depends on the inner ~40% of each image being a smooth,
  low-detail gradient.
