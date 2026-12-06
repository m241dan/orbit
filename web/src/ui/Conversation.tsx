import { useId, useLayoutEffect, useMemo, useRef } from "react";
import { browserClock, type Clock } from "../link/clock";
import type { Entry } from "../state/conversation";
import { isAtBottom } from "../view/following";
import { speakerLabels } from "../view/transcript";
import { type Working, workingLineCount } from "../view/working";
import { conversationTitle } from "../view/workspaces";
import { EntryView } from "./EntryView";
import { WorkingRow } from "./WorkingRow";

/**
 * The conversation window, titled with the session's `name`, and `read-only` after it while
 * it's viewed `readOnly`, showing its `entries` in one timeline that follows the latest output
 * unless the user has scrolled up from the bottom, and below it the `working` row, naming
 * agents by their `roles` and timed by `clock`.
 */
export function Conversation({
  name,
  readOnly = false,
  entries,
  working = [],
  roles = {},
  clock = browserClock,
}: {
  readonly name: string;
  readonly readOnly?: boolean;
  readonly entries: readonly Entry[];
  readonly working?: Working;
  readonly roles?: Readonly<Record<string, string>>;
  readonly clock?: Clock;
}) {
  const titleId = useId();
  const list = useRef<HTMLOListElement>(null);
  const following = useRef(true);
  const workingLines = workingLineCount(working);
  // biome-ignore lint/correctness/useExhaustiveDependencies: new entries, or a taller or shorter working row below, may scroll it to follow.
  useLayoutEffect(() => {
    const shown = list.current;
    if (following.current && shown !== null) {
      shown.scrollTop = shown.scrollHeight;
    }
  }, [entries, workingLines]);
  const scrolled = (event: { readonly currentTarget: HTMLOListElement }) => {
    const { scrollTop, clientHeight, scrollHeight } = event.currentTarget;
    following.current = isAtBottom(scrollTop, clientHeight, scrollHeight);
  };
  const headings = useMemo(() => speakerLabels(entries), [entries]);
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name, readOnly)}</h2>
      <ol className="entries" ref={list} onScroll={scrolled}>
        {entries.map((entry, index) => (
          <EntryView key={entry.id} entry={entry} heading={headings[index] ?? null} />
        ))}
      </ol>
      <WorkingRow working={working} roles={roles} clock={clock} />
    </section>
  );
}
