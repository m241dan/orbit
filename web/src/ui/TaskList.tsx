import {
  memo,
  type RefCallback,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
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
  WHY_LABEL,
  wordTaskActions,
  wordTaskMenu,
} from "../view/tasks";
import { describeTab, TAB_HEADS, type TaskTab } from "../view/taskTabs";
import { Icon } from "./Icon";
import { LensStrip } from "./LensStrip";
import { StatusIcon } from "./StatusIcon";

export interface TaskListActions {
  readonly onSelect: () => void;
  readonly onRow: (id: string) => void;
  readonly onPick: (id: string) => void;
  /**
   * Only the user scrolling the list's own body; not the panel body or another card scrolling, nor
   * the browser clamping the body as its content changes.
   */
  readonly onHold: () => void;
  readonly onEdit: (id: string) => void;
  readonly onAccept: (id: string) => void;
  readonly onRemove: (id: string) => void;
  readonly onWhy: (id: string) => void;
}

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
  const [body, setBody] = useState<HTMLElement | null>(null);
  const placed = useCallback((element: HTMLElement | null) => {
    list.current = element;
    setBody(element);
  }, []);
  const followed = useRef<number | null>(null);
  const intent = useRef<ScrollIntent>(NO_INTENT);
  const [menu, setMenu] = useState<string | null>(null);
  useKeptInView(list, followed, rows, findKeptInView(marked, follows));
  useScrollIntent(body, intent, actions.onHold);
  useHeldByScroll(body, followed, intent, actions.onHold);
  const clicked = (event: { readonly target: EventTarget }) => tellClick(event.target, actions);
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the list's keys are bound on the page.
    <section className={`card task-list${outline}`} aria-label={title} onClick={clicked}>
      <TaskListHead head={TAB_HEADS[tab]} sub={sub} />
      <TaskListBody
        tab={tab}
        placed={placed}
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

function TaskListBody({
  tab,
  placed,
  rows,
  groups,
  shown,
}: {
  readonly tab: TaskTab;
  readonly placed: RefCallback<HTMLElement>;
  readonly rows: readonly TaskRow[];
  readonly groups: readonly ReviewGroup[] | null;
  readonly shown: RowsShown;
}) {
  if (groups !== null) {
    return (
      <div className="card-body review-groups" ref={placed}>
        {groups.map((group) => (
          <ReviewGroupCard key={group.key} group={group} shown={shown} />
        ))}
      </div>
    );
  }
  return (
    <ol className="card-body task-rows" ref={placed}>
      <TaskRowViews rows={rows} shown={shown} />
      {describeTab(tab).newTask === "row" ? (
        <NewTaskRow highlighted={NEW_TASK_ROW === shown.marked} />
      ) : null}
    </ol>
  );
}

interface RowsShown {
  readonly marked: string | null;
  readonly menu: string | null;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
}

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
  const followed = followGroupMark(group, opening, shown.marked);
  if (followed !== opening) {
    setOpening(followed);
  }
  const disclosure = findGroupDisclosure(followed);
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset groups form fields, and a labelled section would be a landmark beside the page's own.
    <div className="review-group" role="group" aria-label={title}>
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
        onClick={() => setOpening(toggleGroupDisclosure(followed))}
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

/** Out of the rows' list, so the rows alone are its items. */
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

function TaskListHead({ head, sub }: { readonly head: string; readonly sub: string }) {
  return (
    <div className="card-head">
      <h2>{head}</h2>
      {sub === "" ? null : <span className="sub">{sub}</span>}
    </div>
  );
}

function tellClick(target: EventTarget, actions: TaskListActions): void {
  const row = findRow(target);
  const element = target as Element;
  if (row === null) {
    actions.onSelect();
  } else if (element.closest(".why-link") !== null) {
    actions.onWhy(row);
  } else if (element.closest(".task-actions") === null) {
    actions.onPick(row);
  } else {
    actions.onRow(row);
  }
}

/** A button out of the tab order, as the list's keys are bound on the page. */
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

interface KeptInView {
  readonly target: string | null;
  readonly on: "target" | "rows";
}

function findKeptInView(marked: string | null, follows: string | null): KeptInView {
  return marked !== null ? { target: marked, on: "target" } : { target: follows, on: "rows" };
}

/**
 * Each scroll it makes leaves in `followed` the `scrollTop` it scrolled to, so the scroll event
 * that fires holds nothing.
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
    const lines = items.map((item) => [findRowTop(item, element), item.offsetHeight] as const);
    const top = followTop(lines, index, element.scrollTop, element.clientHeight);
    if (top !== null) {
      scrollFollowing(element, top, followed);
    }
  }, [list, followed, target, on, moved]);
}

function findRowTop(item: HTMLElement, list: HTMLElement): number {
  const rows = item.parentElement as HTMLElement;
  return (rows === list ? 0 : rows.offsetTop) + item.offsetTop;
}

function scrollFollowing(view: HTMLElement, top: number, followed: { current: number | null }) {
  const before = view.scrollTop;
  view.scrollTop = top;
  followed.current = view.scrollTop === before ? followed.current : view.scrollTop;
}

/**
 * `unbacked` is a scroll with nothing the user did behind it yet, as the browser may fire a wheel's
 * scroll before the wheel.
 */
type ScrollIntent =
  | { readonly kind: "none" }
  | { readonly kind: "held" }
  | { readonly kind: "recent"; readonly at: number }
  | { readonly kind: "unbacked"; readonly at: number };

const NO_INTENT: ScrollIntent = { kind: "none" };
const HELD: ScrollIntent = { kind: "held" };

const INTENT_LASTS_MS = 1000;

const INTENT_TRAILS_MS = 250;

const SCROLL_KEYS: ReadonlySet<string> = new Set([
  "ArrowUp",
  "ArrowDown",
  "PageUp",
  "PageDown",
  "Home",
  "End",
  " ",
]);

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

function isLateIntent(intent: ScrollIntent, at: number): boolean {
  return intent.kind === "unbacked" && at - intent.at <= INTENT_TRAILS_MS;
}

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

function useScrollIntent(
  view: HTMLElement | null,
  intent: { current: ScrollIntent },
  onHold: () => void,
): void {
  useEffect(() => {
    if (view === null) {
      return;
    }
    const told = (event: Event, next: ScrollIntent) => {
      if (isLateIntent(intent.current, event.timeStamp)) {
        onHold();
      }
      intent.current = next;
    };
    const noted = (event: Event) => told(event, { kind: "recent", at: event.timeStamp });
    const held = (event: Event) => told(event, HELD);
    const grabbedScrollbar = (event: Event) => {
      if (event.target === view) {
        held(event);
      }
    };
    const released = (event: Event) => {
      if (intent.current.kind === "held") {
        intent.current = { kind: "recent", at: event.timeStamp };
      }
    };
    const pressed = (event: KeyboardEvent) => {
      if (SCROLL_KEYS.has(event.key)) {
        noted(event);
      }
    };
    const onView = [
      ["pointerdown", grabbedScrollbar],
      ["touchstart", held],
      ["touchmove", held],
      ["wheel", noted],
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
  }, [view, intent, onHold]);
}

/**
 * Scrolls the browser makes by itself, clamping `view` as its content shrinks, tell nothing until
 * what the user does just after backs them.
 */
function useHeldByScroll(
  view: HTMLElement | null,
  followed: { current: number | null },
  intent: { current: ScrollIntent },
  onHold: () => void,
): void {
  useEffect(() => {
    if (view === null) {
      return;
    }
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
  }, [view, followed, intent, onHold]);
}

type TaskRowProps = TaskRow & {
  readonly highlighted: boolean;
  readonly menu: boolean;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
};

/**
 * Compares the lens strip by what it draws, as the rows are built afresh whenever a task changes.
 */
function isSameRow(before: TaskRowProps, after: TaskRowProps): boolean {
  const keys = Object.keys(after) as (keyof TaskRowProps)[];
  return (
    keys.length === Object.keys(before).length &&
    keys.every((key) => key === "strip" || Object.is(before[key], after[key])) &&
    isSameStrip(before.strip, after.strip)
  );
}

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
        {tag === "" ? null : <span className="role-tag">{tag}</span>}
        {details}
        {blocking ? (
          <>
            {" · "}
            <span className="sev-block">{BLOCKING_NOTE}</span>
          </>
        ) : null}
      </div>
      {strip === null ? null : <LensStrip strip={strip} />}
      {reason === null ? null : (
        <div className="t-reason">
          <span className="t-reason-text">{reason}</span>
          <button type="button" tabIndex={-1} className="why-link">
            {WHY_LABEL}
          </button>
        </div>
      )}
    </li>
  );
}, isSameRow);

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

interface MenuItem {
  readonly label: string;
  readonly act: (id: string) => void;
  readonly disabled: boolean;
}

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

function findRow(target: EventTarget): string | null {
  const row = (target as Element).closest("[data-task]");
  return row === null ? null : row.getAttribute("data-task");
}
