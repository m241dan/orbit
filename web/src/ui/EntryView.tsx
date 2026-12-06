import { useState } from "react";
import type { Entry } from "../state/conversation";
import { collapsedLabel, entryBody, PROMPT_MARKER, startsCollapsed } from "../view/transcript";
import { Markdown } from "./Markdown";

/**
 * `entry`, headed by the label row `heading` if it has one, coloured by its kind and dim while
 * its agent thinks out loud.
 */
export function EntryView({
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
}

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
      return <div className="plain">{entry.text}</div>;
  }
}

/**
 * The user's prompt `text`, behind its marker: one of more than 15 lines starts collapsed to its
 * first line, and a click on its marker collapses or expands one of several lines.
 */
function Prompt({ text }: { readonly text: string }) {
  const [collapsed, setCollapsed] = useState(() => startsCollapsed("prompt", text));
  const marker = <span className="marker">{PROMPT_MARKER}</span>;
  if (!text.includes("\n")) {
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
