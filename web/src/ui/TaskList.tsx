import { memo, type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ACCEPT_TASK_KEY } from "../control/task-keys";
import { NEW_TASK_ROW } from "../state/taskList";
import { wordKeyedTitle } from "../view/keys";
import { isSameStrip } from "../view/lensStrip";
import {
  findGroupDisclosure,
  findGroupStatus,
  followGroupMark,
  type GroupFinding,
  type GroupOpening,
  listGroupFindings,
  type ReviewGroup,
  toggleGroupDisclosure,
  wordGroupDisclosure,
  wordReviewGroup,
} from "../view/reviews";
import {
  ACCEPT_LABEL,
  BLOCKING_NOTE,
  EDIT_LABEL,
  followTop,
  NEW_TASK_LABEL,
  REMOVE_LABEL,
  type TaskRow,
  wordTaskActions,
  wordTaskMenu,
} from "../view/tasks";
import { describeTab, TAB_HEADS, type TaskTab } from "../view/taskTabs";
import { Icon } from "./Icon";
import { LensStrip } from "./LensStrip";
import { StatusIcon } from "./StatusIcon";

/** What the user does to the task list, each told to its listener. */
export interface TaskListActions {
  /** The window clicked, which selects it. */
  readonly onSelect: () => void;
  /** A row's menu clicked, by its task's id, which highlights the row. */
  readonly onRow: (id: string) => void;
  /**
   * A row clicked, by its task's id, or `NEW_TASK_ROW`, which edits it on the active list, as the
   * TUI's click does, and otherwise activates the list with the row highlighted.
   */
  readonly onPick: (id: string) => void;
  /**
   * The panel body the list is in scrolled by the user, by the wheel, its scrollbar, touch or the
   * keyboard, which holds the list; a card's own body scrolling inside it isn't the panel body
   * scrolling, nor is the browser clamping or anchoring the panel body as its content changes.
   */
  readonly onHold: () => void;
  /** A row's menu's `Edit` picked, by its task's id. */
  readonly onEdit: (id: string) => void;
  /** A draft's `Accept` button, or a row's menu's `Accept`, picked, by its task's id. */
  readonly onAccept: (id: string) => void;
  /** A row's menu's `Remove` picked, by its task's id. */
  readonly onRemove: (id: string) => void;
}

/**
 * The task list on `tab`, a card headed `Work` or `Reviews` with `sub` muted beside it, if any,
 * its region named `title`, showing `rows`, in `groups` when there are, as on Reviews, each a card
 * headed by its status, title and state, then, on Work, the `New task` row, and `note` under
 * them, if any; the row `marked`, if any, as `findMarkedTaskRow` finds it, marked, which shows its
 * focus, not a ring, while it's `selected` or `active`. The card grows with its rows, and the panel body
 * it's in scrolls: it keeps in view the marked row, as the mark moves, else the row of the task it
 * `follows`, if any, as the rows change, scrolling the panel body as little as it takes; the user
 * scrolling the panel body holds it, and scrolling a card's own body doesn't. Each task's row has a menu, one open at a time. What the user does goes to `actions`.
 */
export const TaskList = memo(function TaskList({
  tab,
  title,
  sub,
  rows,
  groups,
  note,
  marked,
  follows,
  selected,
  active,
  actions,
}: {
  readonly tab: TaskTab;
  readonly title: string;
  readonly sub: string;
  readonly rows: readonly TaskRow[];
  readonly groups: readonly ReviewGroup[] | null;
  readonly note: string | null;
  readonly marked: string | null;
  readonly follows: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: TaskListActions;
}) {
  const list = useRef<HTMLElement>(null);
  const followed = useRef<number | null>(null);
  const intent = useRef<ScrollIntent>(NO_INTENT);
  const [menu, setMenu] = useState<string | null>(null);
  useKeptInView(list, followed, rows, findKeptInView(marked, follows));
  useScrollIntent(list, intent, actions.onHold);
  useHeldByScroll(list, followed, intent, actions.onHold);
  const clicked = (event: { readonly target: EventTarget }) => tellClick(event.target, actions);
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the list's keys are bound on the page.
    <section className={`card task-list${outline}`} aria-label={title} onClick={clicked}>
      <TaskListHead head={TAB_HEADS[tab]} sub={sub} />
      <TaskListBody
        tab={tab}
        list={list}
        rows={rows}
        groups={groups}
        shown={{ marked, menu, onMenu: setMenu, actions }}
      />
      {note === null ? null : (
        <p className="task-note" role="status">
          {note}
        </p>
      )}
    </section>
  );
});

/**
 * The task list card's body on `tab`, `list`: `rows` as `shown` says, then the `New task` row
 * where `tab` ends with it, as Work does; or, when there are `groups`, as on Reviews, a card for
 * each.
 */
function TaskListBody({
  tab,
  list,
  rows,
  groups,
  shown,
}: {
  readonly tab: TaskTab;
  readonly list: RefObject<HTMLElement | null>;
  readonly rows: readonly TaskRow[];
  readonly groups: readonly ReviewGroup[] | null;
  readonly shown: RowsShown;
}) {
  if (groups !== null) {
    return (
      <div className="card-body review-groups" ref={list as RefObject<HTMLDivElement>}>
        {groups.map((group) => (
          <ReviewGroupCard key={group.key} group={group} shown={shown} />
        ))}
      </div>
    );
  }
  return (
    <ol className="card-body task-rows" ref={list as RefObject<HTMLOListElement>}>
      <TaskRowViews rows={rows} shown={shown} />
      {describeTab(tab).newTask === "row" ? (
        <NewTaskRow highlighted={NEW_TASK_ROW === shown.marked} />
      ) : null}
    </ol>
  );
}

/**
 * How the rows show: the row `marked` as highlighted, the row whose `menu` is open, which `onMenu`
 * opens and closes, and the `actions` they act through.
 */
interface RowsShown {
  readonly marked: string | null;
  readonly menu: string | null;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
}

/** A row for each of `rows`, as `shown` says. */
function TaskRowViews({
  rows,
  shown,
}: {
  readonly rows: readonly TaskRow[];
  readonly shown: RowsShown;
}) {
  return rows.map((row) => (
    <TaskRowView
      key={row.id}
      {...row}
      highlighted={row.id === shown.marked}
      menu={shown.menu === row.id}
      onMenu={shown.onMenu}
      actions={shown.actions}
    />
  ));
}

/**
 * The card of the Reviews tab's `group`: its status icon, its title, `Review of #7` or its origin
 * in words, the short commit it reviewed, if any, its state muted beside it, its lens strip and
 * findings, if it reviewed tasks, then its rows, as `shown` says, under a `6 review tasks`
 * disclosure, open while the group runs until the user chooses otherwise, a click on it toggling
 * it and the highlight moving onto one of its rows opening it.
 */
function ReviewGroupCard({
  group,
  shown,
}: {
  readonly group: ReviewGroup;
  readonly shown: RowsShown;
}) {
  const { title, commit, state } = wordReviewGroup(group);
  const [opening, setOpening] = useState<GroupOpening>(() =>
    followGroupMark(group, { chosen: undefined, marked: null }, shown.marked),
  );
  // Following the highlight as it renders, not in an effect, draws the rows it opens before the
  // list keeps the highlighted row in view.
  const followed = followGroupMark(group, opening, shown.marked);
  if (followed !== opening) {
    setOpening(followed);
  }
  const disclosure = findGroupDisclosure(group, followed);
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset groups form fields, and a labelled section would be a landmark beside the page's own.
    <div className="card review-group" role="group" aria-label={title}>
      <div className="card-head">
        <StatusIcon status={findGroupStatus(group)} />
        <span className="group-title">{title}</span>
        {commit === "" ? null : <span className="mono group-commit">{commit}</span>}
        <span className="sub">{state}</span>
      </div>
      {group.strip === null ? null : <LensStrip strip={group.strip} />}
      <GroupFindings findings={listGroupFindings(group)} />
      <button
        type="button"
        tabIndex={-1}
        className="group-disclosure"
        aria-expanded={disclosure === "open"}
        onClick={() => setOpening(toggleGroupDisclosure(group, followed))}
      >
        <Icon name="CHEVRON_DOWN" />
        {wordGroupDisclosure(group)}
      </button>
      {disclosure === "open" ? (
        <ol className="task-rows">
          <TaskRowViews rows={group.rows} shown={shown} />
        </ol>
      ) : null}
    </div>
  );
}

/**
 * The `findings` of a review group, out of the rows' list so the rows alone are its items, each with its id, `F1`, its title, a `blocking` tag if it
 * blocks, and its lens and outcome muted under them, `security · filed as #14`; nothing for none.
 */
function GroupFindings({ findings }: { readonly findings: readonly GroupFinding[] }) {
  if (findings.length === 0) {
    return null;
  }
  return (
    <div className="group-findings">
      {findings.map((finding) => (
        <div key={finding.id} className="finding">
          <span className="fid">{finding.id}</span>
          <span>{finding.title}</span>
          {finding.blocking ? <span className="sev-block">{BLOCKING_NOTE}</span> : <span />}
          <span className="fmeta">{`${finding.lens} · ${finding.outcome}`}</span>
        </div>
      ))}
    </div>
  );
}

/** The task list card's `head`, with `sub` muted beside it, if any. */
function TaskListHead({ head, sub }: { readonly head: string; readonly sub: string }) {
  return (
    <div className="card-head">
      <h2>{head}</h2>
      {sub === "" ? null : <span className="sub">{sub}</span>}
    </div>
  );
}

/**
 * Tell `actions` of a click on `target`: on a row's Accept button or menu, which highlights the
 * row; on a row, which picks it; or elsewhere on the list, which selects it.
 */
function tellClick(target: EventTarget, actions: TaskListActions): void {
  const row = findRow(target);
  if (row === null) {
    actions.onSelect();
  } else if ((target as Element).closest(".task-actions") === null) {
    actions.onPick(row);
  } else {
    actions.onRow(row);
  }
}

/**
 * The list's trailing row on a tab that adds tasks, Work, marked while `highlighted`: a button out
 * of the tab order, as the list's keys are bound on the page, and no task's row.
 */
function NewTaskRow({ highlighted }: { readonly highlighted: boolean }) {
  return (
    <li className="new-task" role="none" data-task={NEW_TASK_ROW}>
      <button type="button" tabIndex={-1} aria-current={highlighted ? "true" : undefined}>
        <Icon name="PLUS" />
        {NEW_TASK_LABEL}
      </button>
    </li>
  );
}

/**
 * When to bring a task's row into view: as the highlight it is moves, for `"target"`, so the
 * rows changing under a held list don't scroll it; or as the rows change too, for `"rows"`, so
 * the task followed stays in view.
 */
interface KeptInView {
  readonly target: string | null;
  readonly on: "target" | "rows";
}

/**
 * What the list keeps in view: the row `marked`, if any, as it moves; else the row of the task it
 * `follows`, as the rows change.
 */
function findKeptInView(marked: string | null, follows: string | null): KeptInView {
  return marked !== null ? { target: marked, on: "target" } : { target: follows, on: "rows" };
}

/**
 * Keep the row of the task `kept.target` of `list` in view in the panel body it's in, as
 * `kept.on` says, with the row above it where there's room, scrolling the panel body only when
 * the row is out of its view; nothing for no target, or one not drawn, as in a closed review
 * group. The rows are the items of `list`'s task rows drawn, one list of them or one per open
 * group, found by their task, and their tops are their own list's, which the panel body
 * places, plus their own within it. Each scroll it makes leaves in `followed` the
 * panel body's `scrollTop` it scrolled to, for the scroll event it fires, so that event holds
 * nothing.
 */
function useKeptInView(
  list: { readonly current: HTMLElement | null },
  followed: { current: number | null },
  rows: readonly TaskRow[],
  kept: KeptInView,
): void {
  const { target, on } = kept;
  const moved = on === "rows" ? rows : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: rows changing scroll only a list that follows.
  useLayoutEffect(() => {
    const element = list.current as HTMLElement;
    const items = [...element.querySelectorAll<HTMLElement>(".task-rows > li")];
    const index = items.findIndex((item) => item.dataset.task === target);
    if (index === -1) {
      return;
    }
    const view = element.closest(".panel-body") as HTMLElement;
    const lines = items.map(
      (item) =>
        [
          (item.parentElement as HTMLElement).offsetTop + item.offsetTop,
          item.offsetHeight,
        ] as const,
    );
    const top = followTop(lines, index, view.scrollTop, view.clientHeight);
    if (top !== null) {
      scrollFollowing(view, top, followed);
    }
  }, [list, followed, target, on, moved]);
}

/**
 * Scroll the panel body `view` to `top`, leaving in `followed` the `scrollTop` it lands on, for
 * the scroll event that fires, unless it didn't move.
 */
function scrollFollowing(view: HTMLElement, top: number, followed: { current: number | null }) {
  const before = view.scrollTop;
  view.scrollTop = top;
  // The panel body clamps what it's given, and fires no scroll event when that moves nothing.
  followed.current = view.scrollTop === before ? followed.current : view.scrollTop;
}

/**
 * What the user last did that may scroll the panel body: nothing yet; a pointer held down on its
 * scrollbar, or a touch on it; or, `at` an event's `timeStamp`, a wheel or a scrolling key over it, or the pointer
 * or touch let go. Or that the panel body scrolled `at` a `timeStamp` with nothing the user did
 * behind it yet, as the browser may fire a wheel's scroll before the wheel.
 */
type ScrollIntent =
  | { readonly kind: "none" }
  | { readonly kind: "held" }
  | { readonly kind: "recent"; readonly at: number }
  | { readonly kind: "unbacked"; readonly at: number };

const NO_INTENT: ScrollIntent = { kind: "none" };
const HELD: ScrollIntent = { kind: "held" };

/** How long after a wheel, a scrolling key or a release the panel body's scrolls are the user's. */
const INTENT_LASTS_MS = 1000;

/** How long after a scroll of the panel body a wheel, key, pointer or touch can still be behind it. */
const INTENT_TRAILS_MS = 250;

/** The keys that scroll the element with focus, as the browser binds them. */
const SCROLL_KEYS: ReadonlySet<string> = new Set([
  "ArrowUp",
  "ArrowDown",
  "PageUp",
  "PageDown",
  "Home",
  "End",
  " ",
]);

/** Whether a scroll of the panel body `at` an event's `timeStamp` is the user's, as `intent` says. */
function isUserScroll(intent: ScrollIntent, at: number): boolean {
  switch (intent.kind) {
    case "none":
    case "unbacked":
      return false;
    case "held":
      return true;
    case "recent":
      return at - intent.at <= INTENT_LASTS_MS;
  }
}

/**
 * Whether what the user did `at` an event's `timeStamp` is behind a scroll of the panel body that
 * fired just before, as `intent` says.
 */
function isLateIntent(intent: ScrollIntent, at: number): boolean {
  return intent.kind === "unbacked" && at - intent.at <= INTENT_TRAILS_MS;
}

/**
 * Whose a scroll of the panel body `view` `at` an event's `timeStamp` is: the list's own, landing
 * where its scroll to keep a row in view left it, `followed`; the user's, as `intent` says; or
 * nobody's yet, `"unbacked"`.
 */
function classifyScroll(
  intent: ScrollIntent,
  at: number,
  followed: number | null,
  view: HTMLElement,
): "own" | "user" | "unbacked" {
  if (followed === view.scrollTop) {
    return "own";
  }
  return isUserScroll(intent, at) ? "user" : "unbacked";
}

/**
 * Whether the wheel `event` scrolls a card's own body inside the panel body rather than the panel
 * body: the card body it's over can still scroll the way it turns.
 */
function isCardBodyWheel(event: WheelEvent): boolean {
  const body = (event.target as Element).closest(".card-body");
  if (body === null) {
    return false;
  }
  const { scrollTop, clientHeight, scrollHeight } = body;
  return event.deltaY < 0 ? scrollTop > 0 : Math.ceil(scrollTop) + clientHeight < scrollHeight;
}

/**
 * Keep in `intent` what the user does that may scroll the panel body `list` is in: a pointer held
 * down on its scrollbar, or a touch on it, until it's let go anywhere; a wheel over it, but not one a card's own body
 * takes; and a key that scrolls it. Each of these, but a release, coming just after a scroll of
 * the panel body nothing backed tells `onHold` of it.
 */
function useScrollIntent(
  list: { readonly current: HTMLElement | null },
  intent: { current: ScrollIntent },
  onHold: () => void,
): void {
  useEffect(() => {
    const view = (list.current as HTMLElement).closest(".panel-body") as HTMLElement;
    const told = (event: Event, next: ScrollIntent) => {
      if (isLateIntent(intent.current, event.timeStamp)) {
        onHold();
      }
      intent.current = next;
    };
    const noted = (event: Event) => told(event, { kind: "recent", at: event.timeStamp });
    const held = (event: Event) => told(event, HELD);
    // A pointer down on the panel body itself, not a card in it, is on its scrollbar.
    const grabbed = (event: Event) => {
      if (event.target === view) {
        held(event);
      }
    };
    const released = (event: Event) => {
      if (intent.current.kind === "held") {
        intent.current = { kind: "recent", at: event.timeStamp };
      }
    };
    const wheeled = (event: WheelEvent) => {
      if (!isCardBodyWheel(event)) {
        noted(event);
      }
    };
    const pressed = (event: KeyboardEvent) => {
      if (SCROLL_KEYS.has(event.key)) {
        noted(event);
      }
    };
    const onView = [
      ["pointerdown", grabbed],
      ["touchstart", held],
      ["touchmove", held],
      ["wheel", wheeled],
      ["keydown", pressed],
    ] as const;
    const onWindow = ["pointerup", "pointercancel", "touchend", "touchcancel"] as const;
    for (const [type, listener] of onView) {
      view.addEventListener(type, listener as EventListener, { passive: true });
    }
    for (const type of onWindow) {
      window.addEventListener(type, released, { passive: true });
    }
    return () => {
      for (const [type, listener] of onView) {
        view.removeEventListener(type, listener as EventListener);
      }
      for (const type of onWindow) {
        window.removeEventListener(type, released);
      }
    };
  }, [list, intent, onHold]);
}

/**
 * Tell `onHold` of each scroll the user makes of the panel body `list` is in, by the wheel, its
 * scrollbar, touch or the keyboard: each scroll event of the panel body itself, which a card's own
 * body scrolling doesn't fire, as scroll events don't bubble, that what the user did backs, as
 * `intent` says. The browser scrolls the panel body by itself too, clamping it as its content
 * shrinks or it grows taller; such a scroll, with nothing the user did shortly before, tells
 * nothing, and is left in `intent`, for what the user did just after to back. Nor does a scroll
 * event landing where the list's own scroll to keep a row in view left the panel body, as
 * `followed` says.
 */
function useHeldByScroll(
  list: { readonly current: HTMLElement | null },
  followed: { current: number | null },
  intent: { current: ScrollIntent },
  onHold: () => void,
): void {
  useEffect(() => {
    const view = (list.current as HTMLElement).closest(".panel-body") as HTMLElement;
    const scrolled = (event: Event) => {
      const scroll = classifyScroll(intent.current, event.timeStamp, followed.current, view);
      followed.current = null;
      if (scroll === "unbacked") {
        intent.current = { kind: "unbacked", at: event.timeStamp };
      }
      if (scroll === "user") {
        onHold();
      }
    };
    view.addEventListener("scroll", scrolled, { passive: true });
    return () => {
      view.removeEventListener("scroll", scrolled);
    };
  }, [list, followed, intent, onHold]);
}

/** What a task's row is drawn from: its `TaskRow`, and how the list shows it. */
type TaskRowProps = TaskRow & {
  readonly highlighted: boolean;
  readonly menu: boolean;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
};

/**
 * Whether a row drawn from `before` draws the same from `after`: each of its props is the same,
 * its lens strip by what it draws, as the rows are built afresh whenever a task changes.
 */
function isSameRow(before: TaskRowProps, after: TaskRowProps): boolean {
  const keys = Object.keys(after) as (keyof TaskRowProps)[];
  return (
    keys.length === Object.keys(before).length &&
    keys.every((key) => key === "strip" || Object.is(before[key], after[key])) &&
    isSameStrip(before.strip, after.strip)
  );
}

/**
 * A task's row, as `TaskRow` says: its status icon, its bare id and title, its role tag and
 * details, ending `blocking` in red on a fix filed for a blocking finding, its lens strip under
 * them, if it was reviewed, the reason it ended in red, if any, an Accept button on a draft and its
 * menu, open while `menu`, which `onMenu` opens and closes, both acting through `actions`; marked
 * while `highlighted`, and drawn again only when one of these changes, so a change to one task
 * redraws its row alone.
 */
const TaskRowView = memo(function TaskRowView({
  id,
  acceptable,
  fix,
  status,
  title,
  tag,
  details,
  blocking,
  strip,
  reason,
  highlighted,
  menu,
  onMenu,
  actions,
}: TaskRowProps) {
  const classes = ["task-row", ...(fix ? ["fix"] : [])];
  return (
    <li
      className={classes.join(" ")}
      data-task={id}
      aria-current={highlighted ? "true" : undefined}
    >
      <StatusIcon status={status} />
      <div className="t-title">
        <span className="tid">{id}</span> {title}
      </div>
      <RowActions id={id} acceptable={acceptable} menu={menu} onMenu={onMenu} actions={actions} />
      <div className="t-meta">
        <span className="role-tag">{tag}</span>
        {details}
        {blocking ? (
          <>
            {" · "}
            <span className="sev-block">{BLOCKING_NOTE}</span>
          </>
        ) : null}
      </div>
      {strip === null ? null : <LensStrip strip={strip} />}
      {reason === null ? null : <div className="t-reason">{reason}</div>}
    </li>
  );
}, isSameRow);

/**
 * The actions at the right of the task `id`'s row: an Accept button while it's `acceptable`, at the
 * row's right edge with the menu under it, and the menu, open while `menu`, as `RowMenu` says.
 */
function RowActions({
  id,
  acceptable,
  menu,
  onMenu,
  actions,
}: {
  readonly id: string;
  readonly acceptable: boolean;
  readonly menu: boolean;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
}) {
  const rowMenu = (
    <RowMenu id={id} acceptable={acceptable} open={menu} onMenu={onMenu} actions={actions} />
  );
  if (!acceptable) {
    return <div className="task-actions">{rowMenu}</div>;
  }
  return (
    <div className="task-actions draft">
      <button
        type="button"
        tabIndex={-1}
        className="btn btn-sm"
        title={wordKeyedTitle(ACCEPT_LABEL, ACCEPT_TASK_KEY)}
        onClick={() => actions.onAccept(id)}
      >
        {ACCEPT_LABEL}
      </button>
      {rowMenu}
    </div>
  );
}

/** An item of a row's menu: its `label`, what it does to the row's task, and whether it's `disabled`. */
interface MenuItem {
  readonly label: string;
  readonly act: (id: string) => void;
  readonly disabled: boolean;
}

/**
 * The menu of the task `id`'s row, for the mouse: a button opening it, or closing it while it's
 * `open`, as `onMenu` hears, and its items, accepting the task while it's `acceptable`, removing
 * it and editing it through `actions`, each closing it.
 */
function RowMenu({
  id,
  acceptable,
  open,
  onMenu,
  actions,
}: {
  readonly id: string;
  readonly acceptable: boolean;
  readonly open: boolean;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
}) {
  const pick = (item: MenuItem) => () => {
    onMenu(null);
    item.act(id);
  };
  const items: readonly MenuItem[] = [
    { label: ACCEPT_LABEL, act: actions.onAccept, disabled: !acceptable },
    { label: REMOVE_LABEL, act: actions.onRemove, disabled: false },
    { label: EDIT_LABEL, act: actions.onEdit, disabled: false },
  ];
  return (
    <div className="task-menu">
      <button
        type="button"
        tabIndex={-1}
        className="btn btn-ghost btn-icon btn-sm menu"
        aria-label={wordTaskActions(id)}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => onMenu(open ? null : id)}
      >
        ⋯
      </button>
      {open ? (
        <div className="menu-pop" role="menu" aria-label={wordTaskMenu(id)}>
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              className="mi"
              role="menuitem"
              tabIndex={-1}
              disabled={item.disabled}
              onClick={pick(item)}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** The id of the task whose row `target` is in, or `NEW_TASK_ROW`; none outside the rows. */
function findRow(target: EventTarget): string | null {
  const row = (target as Element).closest("[data-task]");
  return row === null ? null : row.getAttribute("data-task");
}
