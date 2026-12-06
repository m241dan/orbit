import { memo, useState } from "react";
import type { Entry } from "../state/conversation";
import {
  collapsedLabel,
  entryBody,
  isCollapsible,
  PROMPT_MARKER,
  startsCollapsed,
} from "../view/transcript";
import { Markdown } from "./Markdown";
import { Spinner } from "./Spinner";

/**
 * `entry`, headed by the label row `heading` if it has one, coloured by its kind and dim while
 * its agent thinks out loud. It renders again only when `entry` is a new object or `heading`
 * changes, so a live event re-renders only the entries it changed.
 */
export const EntryView = memo(function EntryView({
  entry,
  heading,
}: {
  readonly entry: Entry;
  readonly heading: string | null;
}) {
  const thinking = entry.turn === null ? "" : " thinking";
  return (
    <li className={`entry entry-${entry.kind}${thinking}`}>
      {heading === null ? null : <div className="speaker">{heading}</div>}
      <Body entry={entry} />
    </li>
  );
});

/** What `entry` draws below its label row: a prompt, markdown, a rule, or its plain text. */
function Body({ entry }: { readonly entry: Entry }) {
  if (entry.kind === "prompt") {
    return <Prompt text={entry.text} />;
  }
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

/**
 * The user's prompt `text`, behind its marker: one of more than 15 lines starts collapsed to its
 * first line, and a click on its marker collapses or expands one of several lines.
 */
function Prompt({ text }: { readonly text: string }) {
  const [collapsed, setCollapsed] = useState(() => startsCollapsed("prompt", text));
  const marker = <span className="marker">{PROMPT_MARKER}</span>;
  if (!isCollapsible("prompt", text)) {
    return (
      <div className="prompt">
        {marker}
        <Markdown text={text} />
      </div>
    );
  }
  const toggle = () => setCollapsed(!collapsed);
  return (
    <div className="prompt">
      {marker}
      {collapsed ? (
        <button type="button" className="collapsed" aria-expanded={false} onClick={toggle}>
          {collapsedLabel(text)}
        </button>
      ) : (
        <>
          <button type="button" className="toggle" aria-expanded={true} onClick={toggle}>
            ▾
          </button>
          <Markdown text={text} />
        </>
      )}
    </div>
  );
}
