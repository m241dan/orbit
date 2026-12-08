import { memo, type RefObject, useId, useLayoutEffect, useMemo, useRef } from "react";
import { browserClock, type Clock } from "../link/clock";
import type { TaskState } from "../protocol";
import type { Entry } from "../state/conversation";
import {
  type Browsing,
  findCollapse,
  findGroupCollapse,
  findMark,
  NO_BROWSING,
} from "../view/browsing";
import { isAtBottom, isAtTop, revealedTop } from "../view/following";
import { filterTabEntries, findShownTab, type Tab, type Thinking } from "../view/tabs";
import { findHeadedTask, findHeadingRole, nameHeadings } from "../view/timeline";
import { groupToolCalls } from "../view/toolGroups";
import { type Working, workingLineCount } from "../view/working";
import { conversationTitle } from "../view/workspaces";
import { EntryView } from "./EntryView";
import { TabStrip } from "./TabStrip";
import { ToolGroupView } from "./ToolGroupView";
import { WorkingRow } from "./WorkingRow";

/** Whether the timeline shows, or the detail pane covers it. */
export type TimelineShown = "shown" | "covered";

/** Where a tab's timeline was left: following the latest output, or scrolled up to `top`. */
type Place = { readonly following: true } | { readonly following: false; readonly top: number };

const FOLLOWING: Place = { following: true };

/** What a window's callbacks do when nothing listens. */
const IGNORED = () => {};

/** What the user does to the conversation window, each told to its listener. */
export interface ConversationActions {
  /** A tab clicked, by its key, `null` for All. */
  readonly onTab?: (key: string | null) => void;
  /** The window clicked, which selects it. */
  readonly onSelect?: () => void;
  /** An entry clicked, by its id, which marks it. */
  readonly onMark?: (id: number) => void;
  /** An entry's collapse marker clicked, by the entry's id. */
  readonly onToggle?: (id: number) => void;
  /** A group of tool calls' head clicked, by the group's id. */
  readonly onToggleGroup?: (id: number) => void;
  /** The timeline scrolled to its top by the user, which asks for earlier entries. */
  readonly onTop?: () => void;
}

/**
 * The conversation window, titled with the session's `name`, the name of the tab shown unless
 * it's All, whether thinking is hidden, and `read-only` after it while it's viewed `readOnly`,
 * outlined while it's `selected`, its `timeline` and working row hidden while the detail pane
 * covers them; above its timeline the strip of its `tabs`, if any, the one
 * keyed `active` shown, and the paging's `note`, if any. The timeline shows the `entries` the tab
 * shown does, leaving out thinking while `thinking` is hidden, each marked and collapsed as
 * `browsing` says, a task's header showing where its task stands among `tasks`, and follows the latest output unless the user has scrolled up from the bottom
 * or the tab holds a mark, each tab keeping its own place; below it the `working` row, naming
 * agents by their `roles`, as the timeline's headings do, and timed by `clock`, and the `corner` saying what the tab shown spent,
 * if it says anything. What the user does goes to `actions`. It renders
 * again only when its props change, so typing in the prompt doesn't lay out its timeline again.
 */
export const Conversation = memo(ConversationWindow);

/** The conversation window, as `Conversation` renders it when its props change. */
function ConversationWindow({
  name,
  readOnly = false,
  timeline = "shown",
  selected = false,
  entries,
  tasks = [],
  tabs = [],
  active = null,
  thinking = "shown",
  browsing = NO_BROWSING,
  note = null,
  working = [],
  roles = {},
  clock = browserClock,
  corner = "",
  ...actions
}: {
  readonly name: string;
  readonly readOnly?: boolean;
  readonly timeline?: TimelineShown;
  readonly selected?: boolean;
  readonly entries: readonly Entry[];
  readonly tasks?: readonly TaskState[];
  readonly tabs?: readonly Tab[];
  readonly active?: string | null;
  readonly thinking?: Thinking;
  readonly browsing?: Browsing;
  readonly note?: string | null;
  readonly working?: Working;
  readonly roles?: Readonly<Record<string, string>>;
  readonly clock?: Clock;
  readonly corner?: string;
} & ConversationActions) {
  const titleId = useId();
  const tab = findShownTab(tabs, active);
  const key = tab.key;
  const { onTab, onSelect, ...told } = { ...NO_ACTIONS, ...actions };
  const label = key === null ? null : tab.name;
  const covered = timeline === "covered";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the window's keys are bound on the page.
    <section
      className={listWindowClasses(selected, covered)}
      aria-labelledby={titleId}
      onClick={onSelect}
    >
      <h2 id={titleId}>{conversationTitle(name, readOnly, label, thinking)}</h2>
      {tabs.length === 0 ? null : <TabStrip tabs={tabs} active={key} onTab={onTab} />}
      {note === null ? null : (
        <p className="paging" role="status">
          {note}
        </p>
      )}
      <Timeline
        shown={{ entries, tasks, roles, thinking }}
        tabKey={key}
        browsing={browsing}
        workingLines={workingLineCount(working)}
        hidden={covered}
        actions={told}
      />
      {covered ? null : <WorkingRow working={working} roles={roles} clock={clock} />}
      {corner === "" ? null : <p className="corner">{corner}</p>}
    </section>
  );
}

/** The window's classes: outlined while it's `selected`, shrunk while its timeline's `covered`. */
function listWindowClasses(selected: boolean, covered: boolean): string {
  return ["conversation", ...(selected ? ["selected"] : []), ...(covered ? ["covered"] : [])].join(
    " ",
  );
}

/** What the window's callbacks do when nothing listens: nothing. */
const NO_ACTIONS: Required<ConversationActions> = {
  onTab: IGNORED,
  onSelect: IGNORED,
  onMark: IGNORED,
  onToggle: IGNORED,
  onToggleGroup: IGNORED,
  onTop: IGNORED,
};

/**
 * What the timeline draws: the `entries`, the `tasks` their headers head, the `roles` of the
 * agents they're by, and whether `thinking` shows.
 */
interface TimelineShows {
  readonly entries: readonly Entry[];
  readonly tasks: readonly TaskState[];
  readonly roles: Readonly<Record<string, string>>;
  readonly thinking: Thinking;
}

/**
 * The timeline of the tab keyed `tabKey`, the reading column: the entries it shows of those
 * `shown`, leaving out thinking while it's hidden, each headed by who speaks it when that
 * changes, a task's header showing where its task stands, each marked and collapsed as
 * `browsing` says, each run of calls by one agent gathered into a group, collapsed or expanded as
 * `browsing` says, scrolled as `useScrolling` says, given how many lines the working row below
 * has, `workingLines`, and kept while it's `hidden`, under the detail pane; an entry or call
 * clicked marks it, and its caret, or a group's head, clicked collapses or expands it, as
 * `actions` hear.
 */
function Timeline({
  shown,
  tabKey,
  browsing,
  workingLines,
  hidden,
  actions,
}: {
  readonly shown: TimelineShows;
  readonly tabKey: string | null;
  readonly browsing: Browsing;
  readonly workingLines: number;
  readonly hidden: boolean;
  readonly actions: Required<
    Pick<ConversationActions, "onMark" | "onToggle" | "onToggleGroup" | "onTop">
  >;
}) {
  const { entries, tasks, roles, thinking } = shown;
  const list = useRef<HTMLOListElement>(null);
  const visibleEntries = useMemo(
    () => filterTabEntries(entries, tabKey, thinking),
    [entries, tabKey, thinking],
  );
  const mark = findMark(browsing, tabKey);
  const scrolled = useScrolling(list, {
    key: tabKey,
    mark,
    visibleEntries,
    workingLines,
    hidden,
    onTop: actions.onTop,
  });
  const headings = useMemo(() => nameHeadingsById(visibleEntries), [visibleEntries]);
  const runs = useMemo(() => groupToolCalls(visibleEntries), [visibleEntries]);
  const clicked = (event: { readonly target: EventTarget }) => {
    const item = (event.target as Element).closest("[data-entry]");
    if (item !== null) {
      actions.onMark(Number(item.getAttribute("data-entry")));
    }
  };
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: entries are marked by key with j/k.
    <ol className="timeline" ref={list} hidden={hidden} onScroll={scrolled} onClick={clicked}>
      {runs.map((run) => {
        if (run.kind === "group") {
          return (
            <ToolGroupView
              key={`group-${run.id}`}
              group={run}
              collapse={findGroupCollapse(browsing, run)}
              mark={mark}
              roles={roles}
              onToggle={actions.onToggleGroup}
            />
          );
        }
        const entry = run.entry;
        const heading = headings.get(entry.id) ?? null;
        return (
          <EntryView
            key={entry.id}
            entry={entry}
            heading={heading}
            role={heading === null ? "" : findHeadingRole(entry.agent, entry.speaker, roles)}
            task={findHeadedTask(entry, tasks)}
            marked={entry.id === mark}
            collapse={findCollapse(browsing, entry)}
            onToggle={actions.onToggle}
          />
        );
      })}
    </ol>
  );
}

/** The heading over each of `entries` that has one, by the entry's id, as `nameHeadings` says. */
function nameHeadingsById(entries: readonly Entry[]): ReadonlyMap<number, string | null> {
  const headings = nameHeadings(entries);
  return new Map(entries.map((entry, index) => [entry.id, headings[index] ?? null]));
}

/** What the timeline's scrolling follows: the tab shown, its mark, and what it shows. */
interface Scrolled {
  readonly key: string | null;
  readonly mark: number | null;
  readonly visibleEntries: readonly Entry[];
  readonly workingLines: number;
  readonly hidden: boolean;
  readonly onTop: () => void;
}

/** The tab shown and its mark, as the timeline last scrolled for them. */
interface Held {
  readonly key: string | null;
  readonly mark: number | null;
}

/**
 * What the timeline of the tab keyed `key` showed when it last scrolled: its `first` and `last`
 * items, and how far down the last sat, `top`, so that entries dropped above it can be made up
 * for.
 */
interface Anchor {
  readonly key: string | null;
  readonly first: Element | null;
  readonly last: HTMLElement;
  readonly top: number;
}

/**
 * Scroll `list` as `scrolled` says: to its tab's mark when the mark moves or the tab changes,
 * holding still while it holds one; else to the latest output while following, or where the
 * tab was left, following again once a mark is let go. Entries dropped from the top, as the
 * conversation's cap drops the oldest, move what it shows up by as much as they took, so it
 * scrolls up by that much to keep it in place. While it's hidden it scrolls nothing, and once it
 * shows again it scrolls to its mark, or follows, afresh. What's returned takes the user's scrolling,
 * noting each tab's place and calling `onTop` on reaching the top.
 */
function useScrolling(
  list: RefObject<HTMLOListElement | null>,
  scrolled: Scrolled,
): (event: { readonly currentTarget: HTMLOListElement }) => void {
  const { key, mark, visibleEntries, workingLines, hidden, onTop } = scrolled;
  const places = useRef(new Map<string | null, Place>());
  const held = useRef<Held | null>(null);
  const anchor = useRef<Anchor | null>(null);
  // The offset the timeline last scrolled itself to, so that scrolling isn't taken as the user's.
  const ours = useRef<number | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: new entries, a taller or shorter working row below, another tab shown, its mark moving or the list shown again may scroll it.
  useLayoutEffect(() => {
    if (hidden) {
      held.current = null;
      anchor.current = null;
      return;
    }
    // A layout effect runs once the list it scrolls is rendered, so its ref is set.
    const shown = list.current as HTMLOListElement;
    const before = held.current;
    held.current = { key, mark };
    const offset = scrollTimeline(shown, places.current, anchor.current, before, scrolled);
    if (offset !== null) {
      ours.current = offset;
    }
    anchor.current = measureHeldAnchor(shown, places.current, scrolled);
  }, [visibleEntries, workingLines, key, mark, hidden]);
  return (event) => {
    const { scrollTop, clientHeight, scrollHeight } = event.currentTarget;
    const theirs = scrollTop !== ours.current;
    ours.current = null;
    const following = isAtBottom(scrollTop, clientHeight, scrollHeight);
    places.current.set(key, following ? FOLLOWING : { following, top: scrollTop });
    if (theirs && isAtTop(scrollTop)) {
      onTop();
    }
  };
}

/**
 * Scroll `list` as `scrolled` says, having held `before` and shown what `anchor` says: up by as
 * much as entries dropped above it took, then to the latest output or where the tab was left
 * among `places` while it has no mark, or to its mark once that moved. The offset it scrolled to,
 * or `null` when it didn't scroll.
 */
function scrollTimeline(
  list: HTMLOListElement,
  places: Map<string | null, Place>,
  anchor: Anchor | null,
  before: Held | null,
  scrolled: Scrolled,
): number | null {
  const { key, mark } = scrolled;
  const shift = measureDropped(list, anchor, key);
  const madeUp = shift < 0 ? makeUpFor(list, places, key, shift) : null;
  if (mark === null) {
    return follow(list, findPlace(places, key, before));
  }
  return isMoved(before, key, mark) ? reveal(list, mark) : madeUp;
}

/** Whether the tab shown, keyed `key`, or its mark, `mark`, moved since the timeline held `before`. */
function isMoved(before: Held | null, key: string | null, mark: number | null): boolean {
  return before?.key !== key || before.mark !== mark;
}

/**
 * What `list` shows while the tab `scrolled` says it shows holds a mark or was left scrolled up
 * among `places`; `null` while it follows the latest output, which nothing dropped above moves,
 * so that following lays nothing out, or shows nothing.
 */
function measureHeldAnchor(
  list: HTMLOListElement,
  places: Map<string | null, Place>,
  scrolled: Scrolled,
): Anchor | null {
  const { key, mark } = scrolled;
  const last = list.lastElementChild;
  const held = mark !== null || places.get(key)?.following === false;
  if (!held || !(last instanceof HTMLElement)) {
    return null;
  }
  return { key, first: list.firstElementChild, last, top: last.offsetTop };
}

/**
 * How far up the entries dropped from the top of `list`, the timeline of the tab keyed `key`,
 * moved what it showed at `anchor`; `0` when none were dropped, as when the tab changed, its
 * first item stayed, its last went too, or entries were added above.
 */
function measureDropped(list: HTMLOListElement, anchor: Anchor | null, key: string | null): number {
  if (anchor === null || anchor.key !== key || list.firstElementChild === anchor.first) {
    return 0;
  }
  return anchor.last.isConnected ? Math.min(0, anchor.last.offsetTop - anchor.top) : 0;
}

/**
 * Scroll `list` up by `shift`, made up for entries dropped above what it shows, noting the place
 * the tab keyed `key` was left among `places` if it doesn't follow the latest output.
 */
function makeUpFor(
  list: HTMLOListElement,
  places: Map<string | null, Place>,
  key: string | null,
  shift: number,
): number {
  list.scrollTop += shift;
  if (places.get(key)?.following === false) {
    places.set(key, { following: false, top: list.scrollTop });
  }
  return list.scrollTop;
}

/**
 * Where the tab keyed `key` was left among `places`, following once it let go of the mark it
 * held `before`.
 */
function findPlace(
  places: Map<string | null, Place>,
  key: string | null,
  before: Held | null,
): Place {
  if (before?.key === key && before.mark !== null) {
    places.set(key, FOLLOWING);
  }
  return places.get(key) ?? FOLLOWING;
}

/** Scroll `list` to the latest output while `place` follows it, else to where it was left. */
function follow(list: HTMLOListElement, place: Place): number {
  list.scrollTop = place.following ? list.scrollHeight : place.top;
  return list.scrollTop;
}

/** Scroll `list` as little as brings its entry `id` into view, if it shows it. */
function reveal(list: HTMLOListElement, id: number): number {
  const item = list.querySelector<HTMLElement>(`[data-entry="${id}"]`);
  if (item !== null) {
    list.scrollTop = revealedTop(
      item.offsetTop,
      item.offsetHeight,
      list.scrollTop,
      list.clientHeight,
    );
  }
  return list.scrollTop;
}
