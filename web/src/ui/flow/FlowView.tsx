import { memo } from "react";
import type { TaskState } from "../../protocol";
import type { FlowDrawing, FlowLook } from "../../state/flow";
import { FLOW_FILTERS, FLOW_TABS, type FlowFilter, type FlowTab } from "../../view/flow/filters";
import {
  FLOW_FILTERS_LABEL,
  FLOW_LABEL,
  FLOW_TABS_LABEL,
  NO_FLOW_TASKS,
  wordFlowItem,
} from "../../view/flow/words";
import { wordKeyedTitle } from "../../view/keys";
import { extractTitle } from "../../view/tasks";
import { MetroDrawing } from "./MetroDrawing";
import { TraceDrawing } from "./TraceDrawing";

/**
 * What the user does in Flow: picks a tab, `onTab`, presses a filter chip, `onFilter`, clicks a
 * task, `onTask`, or clicks anywhere in it, selecting it as a window, `onSelect`.
 */
export interface FlowActions {
  readonly onTab: (tab: FlowTab) => void;
  readonly onFilter: (filter: FlowFilter) => void;
  readonly onTask: (id: string) => void;
  readonly onSelect: () => void;
}

/**
 * The Flow view in the conversation's place: its tool row of the tabs, `tab` selected, each
 * tooltip naming its key, and the filter chips, `filter` pressed; then its drawing area, which
 * says `No tasks yet. Ask the planner for some.` while the session has no tasks, `empty`, and
 * else holds the shown tab's `drawing`, the task `chosen` marked: Metro's map, Trace's gates and
 * waterfall, or the tasks the filter keeps as a plain list on a tab that doesn't draw its own yet. It's outlined while
 * `selected`, and its
 * drawing, keeping the last state, dimmed and busy while the `look` says the link is down.
 */
export const FlowView = memo(function FlowView({
  tab,
  filter,
  drawing,
  empty,
  chosen,
  selected,
  look,
  actions,
}: {
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly drawing: FlowDrawing;
  readonly empty: boolean;
  readonly chosen: string | null;
  readonly selected: boolean;
  readonly look: FlowLook;
  readonly actions: FlowActions;
}) {
  const dimmed = look === "dimmed";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: Flow's keys are bound on the page.
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects Flow, as h/j/k/l do.
    <div className={`flow-view${selected ? " selected" : ""}`} onClick={actions.onSelect}>
      <div className="flow-tools">
        <FlowTabs tab={tab} onTab={actions.onTab} />
        <FlowFilters filter={filter} onFilter={actions.onFilter} />
      </div>
      <section
        className={`flow${dimmed ? " dimmed" : ""}`}
        aria-label={FLOW_LABEL}
        aria-busy={dimmed}
        data-tab={tab}
      >
        {empty ? (
          <p className="flow-empty">{NO_FLOW_TASKS}</p>
        ) : (
          <FlowDrawn drawing={drawing} chosen={chosen} onTask={actions.onTask} />
        )}
      </section>
    </div>
  );
});

/** Flow's tablist, `tab` selected, each tab's tooltip naming its key; a click told to `onTab`. */
function FlowTabs({
  tab,
  onTab,
}: {
  readonly tab: FlowTab;
  readonly onTab: (tab: FlowTab) => void;
}) {
  return (
    <div className="segmented" role="tablist" aria-label={FLOW_TABS_LABEL}>
      {FLOW_TABS.map((each) => (
        <button
          key={each.tab}
          type="button"
          role="tab"
          aria-selected={each.tab === tab}
          title={wordKeyedTitle(each.label, each.key)}
          onClick={() => onTab(each.tab)}
        >
          {each.label}
        </button>
      ))}
    </div>
  );
}

/** Flow's filter chips, `filter` pressed; a click told to `onFilter`. */
function FlowFilters({
  filter,
  onFilter,
}: {
  readonly filter: FlowFilter;
  readonly onFilter: (filter: FlowFilter) => void;
}) {
  return (
    <fieldset className="flow-filters" aria-label={FLOW_FILTERS_LABEL}>
      {FLOW_FILTERS.map((each) => (
        <button
          key={each.filter}
          type="button"
          className="chip"
          aria-pressed={each.filter === filter}
          onClick={() => onFilter(each.filter)}
        >
          {each.label}
        </button>
      ))}
    </fieldset>
  );
}

/** The shown tab's `drawing`, the task `chosen` marked; a click on a task told to `onTask`. */
function FlowDrawn({
  drawing,
  chosen,
  onTask,
}: {
  readonly drawing: FlowDrawing;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  switch (drawing.tab) {
    case "metro":
      return <MetroDrawing metro={drawing.metro} chosen={chosen} onTask={onTask} />;
    case "trace":
      return <TraceDrawing trace={drawing.trace} chosen={chosen} onTask={onTask} />;
    default:
      return <FlowItems tasks={drawing.tasks} chosen={chosen} onTask={onTask} />;
  }
}

/** The slot a tab draws `tasks` in, until it does: a list, the task `chosen` marked. */
function FlowItems({
  tasks,
  chosen,
  onTask,
}: {
  readonly tasks: readonly TaskState[];
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  return (
    <ol className="flow-items">
      {tasks.map((task) => (
        <li key={task.id}>
          <button
            type="button"
            tabIndex={-1}
            aria-current={task.id === chosen ? "true" : undefined}
            onClick={() => onTask(task.id)}
          >
            {wordFlowItem(task.id, extractTitle(task.task.prompt))}
          </button>
        </li>
      ))}
    </ol>
  );
}
