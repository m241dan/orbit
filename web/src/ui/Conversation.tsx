import { useId, useLayoutEffect, useRef } from "react";
import type { Entry } from "../state/conversation";
import { isAtBottom } from "../view/following";
import { speakerLabels } from "../view/transcript";
import { conversationTitle } from "../view/workspaces";
import { EntryView } from "./EntryView";

/**
 * The conversation window, titled with the session's `name`, and `read-only` after it while
 * it's viewed `readOnly`, showing its `entries` in one timeline that follows the latest output
 * unless the user has scrolled up from the bottom.
 */
export function Conversation({
  name,
  readOnly = false,
  entries,
}: {
  readonly name: string;
  readonly readOnly?: boolean;
  readonly entries: readonly Entry[];
}) {
  const titleId = useId();
  const list = useRef<HTMLOListElement>(null);
  const following = useRef(true);
  // biome-ignore lint/correctness/useExhaustiveDependencies: new entries may scroll it to follow.
  useLayoutEffect(() => {
    const shown = list.current;
    if (following.current && shown !== null) {
      shown.scrollTop = shown.scrollHeight;
    }
  }, [entries]);
  const scrolled = (event: { readonly currentTarget: HTMLOListElement }) => {
    const { scrollTop, clientHeight, scrollHeight } = event.currentTarget;
    following.current = isAtBottom(scrollTop, clientHeight, scrollHeight);
  };
  const headings = speakerLabels(entries);
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name, readOnly)}</h2>
      <ol className="entries" ref={list} onScroll={scrolled}>
        {entries.map((entry, index) => (
          <EntryView key={entry.id} entry={entry} heading={headings[index] ?? null} />
        ))}
      </ol>
    </section>
  );
}
