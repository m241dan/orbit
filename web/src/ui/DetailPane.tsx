import { type CSSProperties, memo, useCallback, useId, useLayoutEffect, useRef } from "react";
import type { PaneScroller } from "../control/scroller";
import type { Attribute, Ink } from "../view/ansi";
import type { PaneFit, Row, Span } from "../view/detail";
import { bindScroller } from "./scrolling";

/** The label of the pane's close button. */
export const CLOSE_LABEL = "Close the detail pane";

/**
 * The conversation's detail pane, titled `title`, saying `note` beside it if there is one, and
 * showing `rows`: rules, and lines of text in pieces, each drawn in its tone, its highlight.js
 * classes and its terminal ink. It sits below the conversation, or covering it, as `fit` says;
 * it's outlined while it's `selected`, more so while it's `active`, and starts at the top for each call it `shows`,
 * by id, keeping its place as the same call updates. What scrolls it goes to `onPane`, and
 * `null` once it's gone, a click on it to `onSelect`, and its close button to `onClose`. It's
 * drawn again only when one of these changes.
 */
export const DetailPane = memo(function DetailPane({
  title,
  note,
  rows,
  fit,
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
  readonly fit: PaneFit;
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
  const covering = fit === "covering" ? " covering" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the pane's keys are bound on the page.
    <section className={`detail${outline}${covering}`} aria-labelledby={titleId} onClick={onSelect}>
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
                <span key={place} className={listSpanClasses(span)} style={drawInk(span.ink)}>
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

/** The classes `span` is drawn with: its tone's, and its highlight.js classes. */
function listSpanClasses(span: Span): string {
  return [`tone-${span.tone}`, ...(span.classes ?? [])].join(" ");
}

/** How text with each terminal attribute is drawn. */
const ATTRIBUTE_STYLES: Readonly<Record<Attribute, CSSProperties>> = {
  bold: { fontWeight: "bold" },
  dim: { opacity: 0.6 },
  italic: { fontStyle: "italic" },
  underline: { textDecoration: "underline" },
};

/** How text in a terminal's `ink` is drawn; nothing for text without one. */
function drawInk(ink: Ink | undefined): CSSProperties | undefined {
  if (ink === undefined) {
    return undefined;
  }
  const { foreground, background, attributes } = ink;
  return Object.assign(
    {},
    foreground === null ? {} : { color: foreground },
    background === null ? {} : { backgroundColor: background },
    ...attributes.map((attribute) => ATTRIBUTE_STYLES[attribute]),
  );
}
