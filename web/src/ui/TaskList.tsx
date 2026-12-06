import { memo, useId, useLayoutEffect, useRef } from "react";
import { followTop, type TaskRow } from "../view/tasks";
import { Spinner } from "./Spinner";

/** What the user does to the task list, each told to its listener. */
export interface TaskListActions {
  /** The window clicked, which selects it. */
  readonly onSelect: () => void;
  /** A row clicked, by its task's id, which highlights it. */
  readonly onRow: (id: string) => void;
  /** The list scrolled by the user's wheel, which holds it. */
  readonly onHold: () => void;
}

/**
 * The task list, titled `title`, showing `rows`, the row of the task `highlighted` marked while
 * it's `active`, outlined while it's `selected`, more so while it's `active`. It keeps in view
 * the highlighted row while it's active, else the row of the task it `follows`, if any, scrolling
 * as little as it takes. What the user does goes to `actions`.
 */
export const TaskList = memo(function TaskList({
  title,
  rows,
  highlighted,
  follows,
  selected,
  active,
  actions,
}: {
  readonly title: string;
  readonly rows: readonly TaskRow[];
  readonly highlighted: string | null;
  readonly follows: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: TaskListActions;
}) {
  const titleId = useId();
  const list = useRef<HTMLOListElement>(null);
  const shown = active ? highlighted : null;
  useKeptInView(list, rows, active ? highlighted : follows);
  const clicked = (event: { readonly target: EventTarget }) => {
    const row = (event.target as Element).closest("[data-task]");
    if (row === null) {
      actions.onSelect();
    } else {
      actions.onRow(row.getAttribute("data-task") as string);
    }
  };
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the list's keys are bound on the page.
    <section className={`task-list${outline}`} aria-labelledby={titleId} onClick={clicked}>
      <h2 id={titleId}>{title}</h2>
      <ol className="task-rows" ref={list} onWheel={actions.onHold}>
        {rows.map((row) => (
          <TaskRowView key={row.id} {...row} highlighted={row.id === shown} />
        ))}
      </ol>
    </section>
  );
});

/**
 * Keep the row of the task `target` of `list` in view as `rows` change, with the row above it
 * where there's room, scrolling only when it's out of view; nothing for no target.
 */
function useKeptInView(
  list: { readonly current: HTMLOListElement | null },
  rows: readonly TaskRow[],
  target: string | null,
): void {
  useLayoutEffect(() => {
    const shown = list.current as HTMLOListElement;
    const index = rows.findIndex((row) => row.id === target);
    if (index === -1) {
      return;
    }
    const items = [...shown.children] as HTMLElement[];
    const lines = items.map((item) => [item.offsetTop, item.offsetHeight] as const);
    const top = followTop(lines, index, shown.scrollTop, shown.clientHeight);
    if (top !== null) {
      shown.scrollTop = top;
    }
  }, [list, rows, target]);
}

/**
 * A task's row, as `TaskRow` says, marked while `highlighted`; drawn again only when one of these
 * changes, so a change to one task redraws its row alone.
 */
const TaskRowView = memo(function TaskRowView({
  id,
  fix,
  head,
  running,
  icon,
  title,
  tag,
  details,
  reason,
  highlighted,
}: TaskRow & { readonly highlighted: boolean }) {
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
    </li>
  );
});
