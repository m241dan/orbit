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
import { type Earlier, LOAD_EARLIER_LABEL } from "../view/history";
import { filterTabEntries, findShownTab, type Tab, type Thinking } from "../view/tabs";
import { findHeadedTask, findHeadingRole, findRoleTag, nameHeadingsById } from "../view/timeline";
import { groupToolCalls } from "../view/toolGroups";
import { type Working, workingLineCount } from "../view/working";
import { conversationTitle } from "../view/workspaces";
import { type Decision, DecisionCard } from "./DecisionCard";
import { EntryView } from "./EntryView";
import { TabStrip } from "./TabStrip";
import { ToolGroupView } from "./ToolGroupView";
import { WorkingRow } from "./WorkingRow";

type Place = { readonly following: true } | { readonly following: false; readonly top: number };

const FOLLOWING: Place = { following: true };

const IGNORED = () => {};

interface ConversationActions {
  readonly onTab?: (key: string | null) => void;
  readonly onMark?: (id: number) => void;
  readonly onToggle?: (id: number) => void;
  readonly onToggleGroup?: (id: number) => void;
  readonly onTop?: () => void;
  readonly onEarlier?: () => void;
}

type ConversationProps = {
  readonly name: string;
  readonly readOnly?: boolean;
  readonly entries: readonly Entry[];
  readonly tasks?: readonly TaskState[];
  readonly tabs?: readonly Tab[];
  readonly active?: string | null;
  readonly thinking?: Thinking;
  readonly browsing?: Browsing;
  readonly note?: string | null;
  readonly earlier?: Earlier;
  readonly working?: Working;
  readonly roles?: Readonly<Record<string, string>>;
  readonly clock?: Clock;
  readonly corner?: string;
  readonly decision?: Decision | null;
} & ConversationActions;

/**
 * Rendered again only when its props change, so typing in the prompt doesn't lay out its timeline
 * again.
 */
export const Conversation = memo(ConversationWindow);

function ConversationWindow({
  name,
  readOnly = false,
  entries,
  tasks = [],
  tabs = [],
  active = null,
  thinking = "shown",
  browsing = NO_BROWSING,
  note = null,
  earlier = null,
  working = [],
  roles = {},
  clock = browserClock,
  corner = "",
  decision = null,
  ...actions
}: ConversationProps) {
  const titleId = useId();
  const tab = findShownTab(tabs, active);
  const key = tab.key;
  const { onTab, ...told } = { ...NO_ACTIONS, ...actions };
  const label = key === null ? null : tab.name;
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name, readOnly, label, thinking)}</h2>
      {tabs.length === 0 ? null : (
        <TabStrip tabs={tabs} active={key} held={countHeld(decision)} onTab={onTab} />
      )}
      {note === null ? null : (
        <p className="paging" role="status">
          {note}
        </p>
      )}
      <Timeline
        shown={{ entries, tasks, roles, thinking }}
        tabKey={key}
        decision={decision}
        browsing={browsing}
        earlier={earlier}
        workingLines={workingLineCount(working)}
        actions={told}
      />
      <WorkingRow working={working} roles={roles} clock={clock} />
      {corner === "" ? null : <p className="corner">{corner}</p>}
    </section>
  );
}

function countHeld(decision: Decision | null): number {
  return decision === null ? 0 : decision.waiting + 1;
}

const NO_ACTIONS: Required<ConversationActions> = {
  onTab: IGNORED,
  onMark: IGNORED,
  onToggle: IGNORED,
  onToggleGroup: IGNORED,
  onTop: IGNORED,
  onEarlier: IGNORED,
};

interface TimelineShows {
  readonly entries: readonly Entry[];
  readonly tasks: readonly TaskState[];
  readonly roles: Readonly<Record<string, string>>;
  readonly thinking: Thinking;
}

function Timeline({
  shown,
  tabKey,
  decision,
  browsing,
  earlier,
  workingLines,
  actions,
}: {
  readonly shown: TimelineShows;
  readonly tabKey: string | null;
  readonly decision: Decision | null;
  readonly browsing: Browsing;
  readonly earlier: Earlier;
  readonly workingLines: number;
  readonly actions: Required<
    Pick<ConversationActions, "onMark" | "onToggle" | "onToggleGroup" | "onTop" | "onEarlier">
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
    held: decision?.request ?? null,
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
    <ol className="timeline" ref={list} onScroll={scrolled} onClick={clicked}>
      {earlier === null ? null : <LoadEarlier earlier={earlier} onEarlier={actions.onEarlier} />}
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
            tag={findRoleTag(heading, entry.agent, roles)}
            task={findHeadedTask(entry, tasks)}
            marked={entry.id === mark}
            collapse={findCollapse(browsing, entry)}
            onToggle={actions.onToggle}
          />
        );
      })}
      {decision === null ? null : <DecisionCard decision={decision} />}
    </ol>
  );
}

function LoadEarlier({
  earlier,
  onEarlier,
}: {
  readonly earlier: Earlier;
  readonly onEarlier: () => void;
}) {
  return (
    <li className="load-earlier" role="presentation">
      <button type="button" disabled={earlier === "loading"} onClick={onEarlier}>
        {LOAD_EARLIER_LABEL}
      </button>
    </li>
  );
}

interface Scrolled {
  readonly key: string | null;
  readonly mark: number | null;
  readonly visibleEntries: readonly Entry[];
  readonly workingLines: number;
  readonly held: object | null;
  readonly onTop: () => void;
}

interface Held {
  readonly key: string | null;
  readonly mark: number | null;
}

interface Anchor {
  readonly key: string | null;
  readonly first: Element | null;
  readonly last: HTMLElement;
  readonly top: number;
}

/**
 * Entries dropped from the top by the conversation's cap, or added there by a page of history, are
 * made up for by scrolling as much as they took, so what it shows stays in place.
 */
function useScrolling(
  list: RefObject<HTMLOListElement | null>,
  scrolled: Scrolled,
): (event: { readonly currentTarget: HTMLOListElement }) => void {
  const { key, mark, visibleEntries, workingLines, held: card, onTop } = scrolled;
  const places = useRef(new Map<string | null, Place>());
  const held = useRef<Held | null>(null);
  const anchor = useRef<Anchor | null>(null);
  const selfScrolledOffset = useRef<number | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: new entries, a taller or shorter working row below, a held request's card, another tab shown or its mark moving may scroll it.
  useLayoutEffect(() => {
    const shown = list.current as HTMLOListElement;
    const before = held.current;
    held.current = { key, mark };
    const offset = scrollTimeline(shown, places.current, anchor.current, before, scrolled);
    if (offset !== null) {
      selfScrolledOffset.current = offset;
    }
    anchor.current = measureHeldAnchor(shown, places.current, scrolled);
  }, [visibleEntries, workingLines, card, key, mark]);
  return (event) => {
    const { scrollTop, clientHeight, scrollHeight } = event.currentTarget;
    const theirs = scrollTop !== selfScrolledOffset.current;
    selfScrolledOffset.current = null;
    const following = isAtBottom(scrollTop, clientHeight, scrollHeight);
    places.current.set(key, following ? FOLLOWING : { following, top: scrollTop });
    anchor.current = measureHeldAnchor(event.currentTarget, places.current, scrolled);
    if (theirs && isAtTop(scrollTop)) {
      onTop();
    }
  };
}

function scrollTimeline(
  list: HTMLOListElement,
  places: Map<string | null, Place>,
  anchor: Anchor | null,
  before: Held | null,
  scrolled: Scrolled,
): number | null {
  const { key, mark } = scrolled;
  const shift = measureShift(list, anchor, key);
  const madeUp = shift !== 0 ? makeUpFor(list, places, key, shift) : null;
  if (mark === null) {
    return follow(list, findPlace(places, key, before));
  }
  return isMoved(before, key, mark) ? reveal(list, mark) : madeUp;
}

function isMoved(before: Held | null, key: string | null, mark: number | null): boolean {
  return before?.key !== key || before.mark !== mark;
}

/** `null` while the tab follows the latest output, so that following lays nothing out. */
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
  return { key, first: findFirstItem(list), last, top: last.offsetTop };
}

function findFirstItem(list: HTMLOListElement): Element | null {
  return list.querySelector(":scope > :not(.load-earlier)");
}

function measureShift(list: HTMLOListElement, anchor: Anchor | null, key: string | null): number {
  if (anchor === null || anchor.key !== key || findFirstItem(list) === anchor.first) {
    return 0;
  }
  return anchor.last.isConnected ? anchor.last.offsetTop - anchor.top : 0;
}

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

function follow(list: HTMLOListElement, place: Place): number {
  list.scrollTop = place.following ? list.scrollHeight : place.top;
  return list.scrollTop;
}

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
