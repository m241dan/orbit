/** The task list card's body: the `New task` row as the tab's description says. */

import { render, screen } from "@testing-library/react";
import type { TaskTab } from "../view/taskTabs";
import { TaskList, type TaskListActions } from "./TaskList";

const ACTIONS: TaskListActions = {
  onSelect: () => undefined,
  onRow: () => undefined,
  onPick: () => undefined,
  onHold: () => undefined,
  onEdit: () => undefined,
  onAccept: () => undefined,
  onRemove: () => undefined,
  onWhy: () => undefined,
};

/** The task list on `tab`, in a panel body, its rows ungrouped, with no rows. */
function renderList(tab: TaskTab) {
  return render(
    <div className="panel-body">
      <TaskList
        tab={tab}
        title="Task list"
        sub=""
        rows={[]}
        groups={null}
        note={null}
        marked={null}
        follows={null}
        selected={false}
        active={false}
        actions={ACTIONS}
      />
    </div>,
  );
}

test.each<[TaskTab, number]>([
  ["work", 1],
  ["reviews", 0],
])("the %s tab's ungrouped rows end with %i New task rows", (tab, count) => {
  renderList(tab);

  expect(screen.queryAllByRole("button", { name: "New task" })).toHaveLength(count);
});
