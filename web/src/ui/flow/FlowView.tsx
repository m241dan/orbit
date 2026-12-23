import { memo } from "react";
import type { FlowDrawing, FlowLook, FlowWindow } from "../../state/flow";
import { FLOW_FILTERS, FLOW_TABS, type FlowFilter, type FlowTab } from "../../view/flow/filters";
import {
  FLOW_FILTERS_LABEL,
  FLOW_LABEL,
  FLOW_TABS_LABEL,
  FLOW_WINDOWS,
  NO_FLOW_TASKS,
  WINDOWS_LABEL,
} from "../../view/flow/words";
import { wordKeyedTitle } from "../../view/keys";
import { MetroDrawing } from "./MetroDrawing";
import { OrbitalDrawing } from "./OrbitalDrawing";
import { TraceDrawing } from "./TraceDrawing";

export interface FlowActions {
  readonly onTab: (tab: FlowTab) => void;
  readonly onFilter: (filter: FlowFilter) => void;
  readonly onTask: (id: string) => void;
  readonly onSelect: () => void;
  readonly onWindow: (window: FlowWindow) => void;
}

export const FlowView = memo(function FlowView({
  tab,
  filter,
  window,
  drawing,
  empty,
  chosen,
  selected,
  look,
  actions,
}: {
  readonly tab: FlowTab;
  readonly filter: FlowFilter;
  readonly window: FlowWindow;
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
        <FlowWindows window={window} onWindow={actions.onWindow} />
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

function FlowWindows({
  window,
  onWindow,
}: {
  readonly window: FlowWindow;
  readonly onWindow: (window: FlowWindow) => void;
}) {
  return (
    <fieldset className="segmented flow-windows" aria-label={WINDOWS_LABEL}>
      {FLOW_WINDOWS.map((each) => (
        <button
          key={each.window}
          type="button"
          aria-pressed={each.window === window}
          onClick={() => onWindow(each.window)}
        >
          {each.label}
        </button>
      ))}
    </fieldset>
  );
}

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
    case "orbital":
      return <OrbitalDrawing orbital={drawing.orbital} chosen={chosen} onTask={onTask} />;
    case "metro":
      return <MetroDrawing metro={drawing.metro} chosen={chosen} onTask={onTask} />;
    case "trace":
      return <TraceDrawing trace={drawing.trace} chosen={chosen} onTask={onTask} />;
  }
}
