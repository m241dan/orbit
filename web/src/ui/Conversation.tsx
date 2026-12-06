import { useId, useLayoutEffect, useMemo, useRef } from "react";
import { browserClock, type Clock } from "../link/clock";
import type { Entry } from "../state/conversation";
import { isAtBottom } from "../view/following";
import { shownTab, type Tab, type Thinking, tabEntries } from "../view/tabs";
import { speakerLabels } from "../view/transcript";
import { type Working, workingLineCount } from "../view/working";
import { conversationTitle } from "../view/workspaces";
import { EntryView } from "./EntryView";
import { TabStrip } from "./TabStrip";
import { WorkingRow } from "./WorkingRow";

/** Where a tab's timeline was left: following the latest output, or scrolled up to `top`. */
type Place = { readonly following: true } | { readonly following: false; readonly top: number };

const FOLLOWING: Place = { following: true };

/**
 * The conversation window, titled with the session's `name`, the name of the tab shown unless
 * it's All, whether thinking is hidden, and `read-only` after it while it's viewed `readOnly`;
 * above its timeline the strip of its `tabs`, if any, the one keyed `active` shown, a tab clicked
 * going to `onTab`. The timeline shows the `entries` the tab shown does, leaving out thinking
 * while `thinking` is hidden, and follows the latest output unless the user has scrolled up from
 * the bottom, each tab keeping its own place; below it the `working` row, naming agents by their
 * `roles` and timed by `clock`.
 */
export function Conversation({
  name,
  readOnly = false,
  entries,
  tabs = [],
  active = null,
  thinking = "shown",
  onTab = () => {},
  working = [],
  roles = {},
  clock = browserClock,
}: {
  readonly name: string;
  readonly readOnly?: boolean;
  readonly entries: readonly Entry[];
  readonly tabs?: readonly Tab[];
  readonly active?: string | null;
  readonly thinking?: Thinking;
  readonly onTab?: (key: string | null) => void;
  readonly working?: Working;
  readonly roles?: Readonly<Record<string, string>>;
  readonly clock?: Clock;
}) {
  const titleId = useId();
  const list = useRef<HTMLOListElement>(null);
  const places = useRef(new Map<string | null, Place>());
  const tab = shownTab(tabs, active);
  const key = tab.key;
  const shownEntries = useMemo(() => tabEntries(entries, key, thinking), [entries, key, thinking]);
  const workingLines = workingLineCount(working);
  // biome-ignore lint/correctness/useExhaustiveDependencies: new entries, a taller or shorter working row below, or another tab shown may scroll it.
  useLayoutEffect(() => {
    // A layout effect runs once the list it scrolls is rendered, so its ref is set.
    const shown = list.current as HTMLOListElement;
    const place = places.current.get(key) ?? FOLLOWING;
    shown.scrollTop = place.following ? shown.scrollHeight : place.top;
  }, [shownEntries, workingLines, key]);
  const scrolled = (event: { readonly currentTarget: HTMLOListElement }) => {
    const { scrollTop, clientHeight, scrollHeight } = event.currentTarget;
    const following = isAtBottom(scrollTop, clientHeight, scrollHeight);
    places.current.set(key, following ? FOLLOWING : { following, top: scrollTop });
  };
  const headings = useMemo(() => speakerLabels(shownEntries), [shownEntries]);
  const label = key === null ? null : tab.name;
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name, readOnly, label, thinking)}</h2>
      {tabs.length === 0 ? null : <TabStrip tabs={tabs} active={key} onTab={onTab} />}
      <ol className="entries" ref={list} onScroll={scrolled}>
        {shownEntries.map((entry, index) => (
          <EntryView key={entry.id} entry={entry} heading={headings[index] ?? null} />
        ))}
      </ol>
      <WorkingRow working={working} roles={roles} clock={clock} />
    </section>
  );
}
