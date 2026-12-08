import { type CSSProperties, memo, useCallback, useLayoutEffect, useRef } from "react";
import { CLOSE_DETAIL_KEY, COPY_DETAIL_KEY } from "../control/detail-keys";
import type { PaneScroller } from "../control/scroller";
import type { Attribute, Ink } from "../view/ansi";
import type { DetailDiff, DetailHead, DiffLine, Row, Span } from "../view/detail";
import { Avatar } from "./EntryView";
import { Kbd, wordKeyedTitle } from "./Kbd";
import { Icon } from "./NavLists";
import { bindScroller } from "./scrolling";

/** The label of the inspector's close button. */
export const CLOSE_LABEL = "Close the detail pane";

const CLOSE_PATH = "M6 6l12 12M18 6L6 18";

/** What a diff line's marker column shows for each kind of line. */
const SIGNS: Readonly<Record<DiffLine["kind"], string>> = {
  kept: " ",
  added: "+",
  removed: "−",
  hunk: "",
};

/** The classes of a diff line of each kind. */
const LINE_CLASSES: Readonly<Record<DiffLine["kind"], string>> = {
  kept: "ln",
  added: "ln a",
  removed: "ln d",
  hunk: "hunk",
};

/**
 * What the inspector shows: the region's `label`, its `head`, who made the call, `maker`, and
 * their `role`, if known, the edit's `diff`, if it's one, the `rows` of what it shows besides,
 * and the `note` of a copy, if any.
 */
export interface InspectorShown {
  readonly label: string;
  readonly head: DetailHead;
  readonly maker: string;
  readonly role: string | null;
  readonly diff: DetailDiff | null;
  readonly rows: readonly Row[];
  readonly note: string | null;
}

/**
 * What the user does to the inspector: what scrolls its body goes to `onPane`, and `null` once
 * it's gone, a click on it to `onSelect`, its Copy button to `onCopy` and its close button to
 * `onClose`.
 */
export interface InspectorActions {
  readonly onPane: (scroller: PaneScroller | null) => void;
  readonly onSelect: () => void;
  readonly onCopy: () => void;
  readonly onClose: () => void;
}

/**
 * The detail pane as an inspector filling the right panel's column: a head with the tool as a
 * role tag, the call's title, a Copy button and a close button; then who made the call and an
 * edit's lines added and removed; then an edit's diff, numbered, and the rest of what it
 * `shown`s: rules, and lines of text in pieces, each drawn in its tone, its highlight.js classes
 * and its terminal ink. It's outlined while it's `selected`, more so while it's `active`, and
 * starts at the top for each call it `shows`, by id, keeping its place as the same call updates.
 * What the user does goes to `actions`. It's drawn again only when one of these changes.
 */
export const Inspector = memo(function Inspector({
  shown,
  shows,
  selected,
  active,
  actions,
}: {
  readonly shown: InspectorShown;
  readonly shows: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: InspectorActions;
}) {
  const { onPane, onSelect } = actions;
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
    <section className={`panel inspector${outline}`} aria-label={shown.label} onClick={onSelect}>
      <InspectorHead head={shown.head} actions={actions} />
      <div className="panel-body inspector-body" ref={attached}>
        <MakerLine shown={shown} />
        {shown.diff === null ? null : <DiffView diff={shown.diff} />}
        <RowsView rows={shown.rows} />
      </div>
    </section>
  );
});

/** The inspector's `head`: the tool, the title, then Copy and close, told to `actions`. */
function InspectorHead({
  head,
  actions,
}: {
  readonly head: DetailHead;
  readonly actions: InspectorActions;
}) {
  const { onCopy, onClose } = actions;
  return (
    <div className="panel-head">
      {head.tool === null ? null : <span className="role-tag">{head.tool}</span>}
      <span className="inspector-title">{head.title}</span>
      <button
        type="button"
        className="btn btn-sm"
        title={wordKeyedTitle("Copy the call's whole output", COPY_DETAIL_KEY)}
        onClick={(event) => {
          event.stopPropagation();
          onCopy();
        }}
      >
        Copy <Kbd name={COPY_DETAIL_KEY} />
      </button>
      <button
        type="button"
        className="btn btn-icon btn-ghost btn-sm"
        aria-label={CLOSE_LABEL}
        title={wordKeyedTitle("Close", CLOSE_DETAIL_KEY)}
        onClick={(event) => {
          event.stopPropagation();
          onClose();
        }}
      >
        <Icon path={CLOSE_PATH} />
      </button>
    </div>
  );
}

/**
 * Who made the call `shown`, with their role's avatar if it's known, the note of a copy, if any,
 * and an edit's lines added and removed.
 */
function MakerLine({ shown }: { readonly shown: InspectorShown }) {
  const { maker, role, note, diff } = shown;
  return (
    <div className="inspector-maker">
      {role === null ? null : <Avatar role={role} />}
      <span>{maker}</span>
      {note === null ? null : <span role="status">{note}</span>}
      {diff === null ? null : (
        <span className="inspector-change">
          <span className="add">+{diff.change[0]}</span>{" "}
          <span className="del">−{diff.change[1]}</span>
        </span>
      )}
    </div>
  );
}

/** An edit's `diff`: its path over its lines, each after its number and its marker. */
function DiffView({ diff }: { readonly diff: DetailDiff }) {
  return (
    <div className="diff">
      <div className="diff-head">{diff.path}</div>
      {diff.lines.map((line, index) =>
        line.kind === "hunk" ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: lines have no identity but their place.
          <div key={index} className="hunk">
            {line.text}
          </div>
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: lines have no identity but their place.
          <div key={index} className={LINE_CLASSES[line.kind]}>
            <span className="n">{line.number ?? ""}</span>
            <span className="s">{SIGNS[line.kind]}</span>
            <span>{line.text}</span>
          </div>
        ),
      )}
    </div>
  );
}

/** The `rows` of what the inspector shows besides a diff: rules, and lines of text in pieces. */
function RowsView({ rows }: { readonly rows: readonly Row[] }) {
  return (
    <div className="inspector-rows">
      {rows.map((row, index) =>
        row.kind === "rule" ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place.
          <hr key={index} className="inspector-rule" />
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place.
          <div key={index} className="inspector-line">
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
  );
}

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
