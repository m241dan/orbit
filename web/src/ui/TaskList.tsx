import { memo, useId, useLayoutEffect, useRef, useState } from "react";
import { NEW_TASK_ROW } from "../state/taskList";
import { followTop, NEW_TASK_LABEL, type TaskRow } from "../view/tasks";
import { Spinner } from "./Spinner";

/** The labels of a row's menu's items. */
export const ACCEPT_LABEL = "Accept";
export const REMOVE_LABEL = "Remove";
export const EDIT_LABEL = "Edit";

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
  /** The list scrolled by the user's wheel, which holds it. */
  readonly onHold: () => void;
  /** A row's menu's `Edit` picked, by its task's id. */
  readonly onEdit: (id: string) => void;
  /** A row's menu's `Accept` picked, by its task's id. */
  readonly onAccept: (id: string) => void;
  /** A row's menu's `Remove` picked, by its task's id. */
  readonly onRemove: (id: string) => void;
}

/**
 * The task list, titled `title`, showing `rows`, then the `+ new task` row, and `note` under
 * them, if any, with `subtitle` at its foot, if any, where the TUI's has its border's subtitle; the row `highlighted` marked while it's `active`, outlined while it's `selected`,
 * more so while it's `active`. It keeps in view the highlighted row while it's active, as the
 * highlight moves, else the row of the task it `follows`, if any, as the rows change, scrolling as
 * little as it takes. Each task's row has a menu, one open at a time. What the user does goes to `actions`.
 */
export const TaskList = memo(function TaskList({
  title,
  subtitle,
  rows,
  note,
  highlighted,
  follows,
  selected,
  active,
  actions,
}: {
  readonly title: string;
  readonly subtitle: string;
  readonly rows: readonly TaskRow[];
  readonly note: string | null;
  readonly highlighted: string | null;
  readonly follows: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: TaskListActions;
}) {
  const titleId = useId();
  const list = useRef<HTMLOListElement>(null);
  const [menu, setMenu] = useState<string | null>(null);
  const marked = active ? highlighted : null;
  useKeptInView(
    list,
    rows,
    active ? { target: highlighted, on: "target" } : { target: follows, on: "rows" },
  );
  const clicked = (event: { readonly target: EventTarget }) => tellClick(event.target, actions);
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the list's keys are bound on the page.
    <section className={`task-list${outline}`} aria-labelledby={titleId} onClick={clicked}>
      <h2 id={titleId}>{title}</h2>
      <ol className="task-rows" ref={list} onWheel={actions.onHold}>
        {rows.map((row) => (
          <TaskRowView
            key={row.id}
            {...row}
            highlighted={row.id === marked}
            menu={menu === row.id}
            onMenu={setMenu}
            actions={actions}
          />
        ))}
        <NewTaskRow highlighted={NEW_TASK_ROW === marked} />
      </ol>
      <ListFoot note={note} subtitle={subtitle} />
    </section>
  );
});

/**
 * Tell `actions` of a click on `target`: on a row's menu, which highlights the row; on a row,
 * which picks it; or elsewhere on the list, which selects it.
 */
function tellClick(target: EventTarget, actions: TaskListActions): void {
  const row = findRow(target);
  if (row === null) {
    actions.onSelect();
  } else if ((target as Element).closest(".task-menu") === null) {
    actions.onPick(row);
  } else {
    actions.onRow(row);
  }
}

/** What's under the list's rows: `note`, if any, then `subtitle`, if any. */
function ListFoot({ note, subtitle }: { readonly note: string | null; readonly subtitle: string }) {
  return (
    <>
      {note === null ? null : (
        <p className="task-note" role="status">
          {note}
        </p>
      )}
      {subtitle === "" ? null : <p className="pane-subtitle">{subtitle}</p>}
    </>
  );
}

/**
 * The list's trailing row, to add a task, marked while `highlighted`: a button out of the tab
 * order, as the list's keys are bound on the page, and no task's row.
 */
function NewTaskRow({ highlighted }: { readonly highlighted: boolean }) {
  return (
    <li className="task-row new-task" role="none" data-task={NEW_TASK_ROW}>
      <button
        type="button"
        tabIndex={-1}
        className={highlighted ? "highlighted" : undefined}
        aria-current={highlighted ? "true" : undefined}
      >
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
 * Keep the row of the task `kept.target` of `list` in view, as `kept.on` says, with the row above
 * it where there's room, scrolling only when it's out of view; nothing for no target.
 */
function useKeptInView(
  list: { readonly current: HTMLOListElement | null },
  rows: readonly TaskRow[],
  kept: KeptInView,
): void {
  const { target, on } = kept;
  const latest = useRef(rows);
  latest.current = rows;
  const moved = on === "rows" ? rows : null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: rows changing scroll only a list that follows.
  useLayoutEffect(() => {
    const element = list.current as HTMLOListElement;
    const current = latest.current;
    const index =
      target === NEW_TASK_ROW ? current.length : current.findIndex((row) => row.id === target);
    if (index === -1) {
      return;
    }
    const items = [...element.children] as HTMLElement[];
    const lines = items.map((item) => [item.offsetTop, item.offsetHeight] as const);
    const top = followTop(lines, index, element.scrollTop, element.clientHeight);
    if (top !== null) {
      element.scrollTop = top;
    }
  }, [list, target, on, moved]);
}

/**
 * A task's row, as `TaskRow` says, marked while `highlighted`, with its menu, open while `menu`,
 * which `onMenu` opens and closes, its items picked through `actions`; drawn again only when one
 * of these changes, so a change to one task redraws its row alone.
 */
const TaskRowView = memo(function TaskRowView({
  id,
  acceptable,
  fix,
  head,
  running,
  icon,
  title,
  tag,
  details,
  reason,
  highlighted,
  menu,
  onMenu,
  actions,
}: TaskRow & {
  readonly highlighted: boolean;
  readonly menu: boolean;
  readonly onMenu: (id: string | null) => void;
  readonly actions: TaskListActions;
}) {
  const classes = ["task-row", ...(fix ? ["fix"] : []), ...(highlighted ? ["highlighted"] : [])];
  return (
    <li
      className={classes.join(" ")}
      data-task={id}
      aria-current={highlighted ? "true" : undefined}
    >
      <div className="task-head">
        {`${head} `}
        {running ? <Spinner /> : `${icon} `}
        <span className="task-title">{title}</span>
        <span className="task-tag">{`  ${tag}`}</span>
      </div>
      <div className="task-details">{details}</div>
      {reason === null ? null : <div className="task-reason">{reason}</div>}
      <RowMenu id={id} acceptable={acceptable} open={menu} onMenu={onMenu} actions={actions} />
    </li>
  );
});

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
        aria-label={`Actions for task ${id}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => onMenu(open ? null : id)}
      >
        ⋯
      </button>
      {open ? (
        <div role="menu" aria-label={`Task ${id}`}>
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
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
