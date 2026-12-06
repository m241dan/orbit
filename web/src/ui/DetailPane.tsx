import { memo, useCallback, useId, useLayoutEffect, useRef } from "react";
import type { PaneScroller } from "../control/detail-keys";
import type { Row } from "../view/detail";

/** The label of the pane's close button. */
export const CLOSE_LABEL = "Close the detail pane";

/** How far a line scrolls the pane when its line height isn't known, in pixels. */
const FALLBACK_LINE = 16;

/** What scrolls `pane` a line at a time, by its line height, or 16px when that's unknown. */
function bindScroller(pane: HTMLElement): PaneScroller {
  return {
    scrollBy: (lines) => {
      const line = Number.parseFloat(getComputedStyle(pane).lineHeight) || FALLBACK_LINE;
      pane.scrollTop += lines * line;
    },
  };
}

/**
 * The conversation's detail pane, titled `title`, saying `note` beside it if there is one, and
 * showing `rows`: rules, and lines of text in pieces, each drawn in its tone. It's outlined while
 * it's `selected`, more so while it's `active`, and starts at the top for each call it `shows`,
 * by id, keeping its place as the same call updates. What scrolls it goes to `onPane`, and
 * `null` once it's gone, a click on it to `onSelect`, and its close button to `onClose`. It's
 * drawn again only when one of these changes.
 */
export const DetailPane = memo(function DetailPane({
  title,
  note,
  rows,
  shows,
  selected,
  active,
  onPane,
  onSelect,
  onClose,
}: {
  readonly title: string;
  readonly note: string | null;
  readonly rows: readonly Row[];
  readonly shows: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly onPane: (scroller: PaneScroller | null) => void;
  readonly onSelect: () => void;
  readonly onClose: () => void;
}) {
  const titleId = useId();
  const body = useRef<HTMLDivElement | null>(null);
  const attached = useCallback(
    (pane: HTMLDivElement | null) => {
      body.current = pane;
      onPane(pane === null ? null : bindScroller(pane));
    },
    [onPane],
  );
  // biome-ignore lint/correctness/useExhaustiveDependencies: another call shown starts at the top.
  useLayoutEffect(() => {
    (body.current as HTMLDivElement).scrollTop = 0;
  }, [shows]);
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the pane's keys are bound on the page.
    <section className={`detail${outline}`} aria-labelledby={titleId} onClick={onSelect}>
      <header className="detail-head">
        <h2 id={titleId}>{title}</h2>
        {note === null ? null : (
          <span className="detail-note" role="status">
            {note}
          </span>
        )}
        <button
          type="button"
          className="detail-close"
          aria-label={CLOSE_LABEL}
          onClick={(event) => {
            event.stopPropagation();
            onClose();
          }}
        >
          ×
        </button>
      </header>
      <div className="detail-body" ref={attached}>
        {rows.map((row, index) =>
          row.kind === "rule" ? (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place.
            <hr key={index} className="detail-rule" />
          ) : (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place.
            <div key={index} className="detail-line">
              {row.spans.map((span, place) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: spans have no identity but their place.
                <span key={place} className={`tone-${span.tone}`}>
                  {span.text}
                </span>
              ))}
            </div>
          ),
        )}
      </div>
    </section>
  );
});
