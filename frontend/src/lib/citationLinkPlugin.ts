import { findAndReplace } from "mdast-util-find-and-replace";
import type { Link, Root } from "mdast";

const CITATION_PATTERN = /\[(\d+)\]/g;

export function citationAnchorId(messageId: string, citationNumber: number): string {
  return `citation-${messageId}-${citationNumber}`;
}

/**
 * Turns literal "[N]" text into a link to `#citation-<messageId>-<N>`, but
 * only when N falls within this message's own citation count — anything
 * else (an out-of-range number, or a "[N]" that's part of unrelated text)
 * is left alone. Built per rendered message because the valid range and
 * target ids both depend on which message this is.
 */
export function createCitationLinkPlugin(messageId: string, citationCount: number) {
  // A unified "attacher": called once with no arguments to produce the
  // actual transformer that runs against each tree.
  return function citationLinkAttacher() {
    return function citationLinkTransformer(tree: Root) {
      if (citationCount <= 0) return;

      findAndReplace(tree, [
        [
          CITATION_PATTERN,
          (fullMatch: string, numberText: string): Link | false => {
            const n = Number(numberText);
            if (n < 1 || n > citationCount) return false;
            return {
              type: "link",
              url: `#${citationAnchorId(messageId, n)}`,
              children: [{ type: "text", value: fullMatch }],
            };
          },
        ],
      ]);
    };
  };
}
