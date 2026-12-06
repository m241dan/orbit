import { memo, type ReactNode } from "react";
import type { Entry } from "../state/conversation";
import type { Collapse } from "../view/browsing";
import { collapsedLabel, entryBody, PROMPT_MARKER } from "../view/transcript";
import { Markdown } from "./Markdown";
import { Spinner } from "./Spinner";

/** The marker in the left gutter of the entry the conversation marks. */
export const GUTTER_MARKER = "▌";

/**
 * `entry`, headed by the label row `heading` if it has one, coloured by its kind and dim while
 * its agent thinks out loud, marked `▌` in the left gutter if it's `marked`, and `collapse`d to
 * its first line, or expanded, if it can be, a click on its marker going to `onToggle`. It
 * renders again only when `entry` is a new object or another prop changes, so a live event
 * re-renders only the entries it changed.
 */
export const EntryView = memo(function EntryView({
  entry,
  heading,
  marked = false,
  collapse = null,
  onToggle,
}: {
  readonly entry: Entry;
  readonly heading: string | null;
  readonly marked?: boolean;
  readonly collapse?: Collapse | null;
  readonly onToggle: (id: number) => void;
}) {
  const thinking = entry.turn === null ? "" : " thinking";
  const mark = marked ? " marked" : "";
  return (
    <li
      className={`entry entry-${entry.kind}${thinking}${mark}`}
      data-entry={entry.id}
      aria-current={marked ? "true" : undefined}
    >
      {marked ? (
        <span className="gutter" aria-hidden="true">
          {GUTTER_MARKER}
        </span>
      ) : null}
      {heading === null ? null : <div className="speaker">{heading}</div>}
      <Prompted kind={entry.kind}>
        <Collapsible text={entry.text} collapse={collapse} onToggle={() => onToggle(entry.id)}>
          <Body entry={entry} />
        </Collapsible>
      </Prompted>
    </li>
  );
});

/**
 * `children`, the entry showing `text` drawn in full: as they are if it can't `collapse`; else marked `▾` while expanded, or only `text`'s first line
 * and how many lines follow, marked `▸`, while collapsed; a click on the marker going to
 * `onToggle`.
 */
function Collapsible({
  text,
  collapse,
  onToggle,
  children,
}: {
  readonly text: string;
  readonly collapse: Collapse | null;
  readonly onToggle: () => void;
  readonly children: ReactNode;
}) {
  if (collapse === null) {
    return children;
  }
  if (collapse === "collapsed") {
    return (
      <button type="button" className="collapsed" aria-expanded={false} onClick={onToggle}>
        {collapsedLabel(text)}
      </button>
    );
  }
  return (
    <div className="expanded">
      <button type="button" className="toggle" aria-expanded={true} onClick={onToggle}>
        ▾
      </button>
      {children}
    </div>
  );
}

/** `children` behind the prompt marker if they draw a prompt, an entry of `kind`; else as they are. */
function Prompted({
  kind,
  children,
}: {
  readonly kind: Entry["kind"];
  readonly children: ReactNode;
}) {
  if (kind !== "prompt") {
    return children;
  }
  return (
    <div className="prompt">
      <span className="marker">{PROMPT_MARKER}</span>
      {children}
    </div>
  );
}

/** What `entry` draws below its label row: markdown, a rule, or its plain text. */
function Body({ entry }: { readonly entry: Entry }) {
  switch (entryBody(entry.kind)) {
    case "markdown":
      return <Markdown text={entry.text} />;
    case "rule":
      return <div className="rule">{entry.text}</div>;
    default:
      return <Plain text={entry.text} spinner={entry.spinner} />;
  }
}

/** Plain `text`, the spinner turning at its place `spinner` in it while its call runs. */
function Plain({ text, spinner }: { readonly text: string; readonly spinner: number | null }) {
  if (spinner === null) {
    return <div className="plain">{text}</div>;
  }
  return (
    <div className="plain">
      {text.slice(0, spinner)}
      <Spinner />
      {text.slice(spinner)}
    </div>
  );
}
