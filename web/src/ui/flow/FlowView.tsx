import { memo, useMemo } from "react";
import type { WebGLSupport } from "../../link/webgl";
import type { FlowDimension, FlowDrawing, FlowLook, FlowWindow } from "../../state/flow";
import { FLOW_FILTERS, FLOW_TABS, type FlowFilter, type FlowTab } from "../../view/flow/filters";
import type { Metro } from "../../view/flow/metro";
import { layoutMetro3d } from "../../view/flow/metro3d";
import type { Orbital } from "../../view/flow/orbital";
import {
  layoutOrbital3d,
  listLegendKinds,
  type Orbital3dCard,
  type OrbitalStrips,
} from "../../view/flow/orbital3d";
import type { Trace } from "../../view/flow/trace";
import { layoutTrace3d, type Trace3dShare } from "../../view/flow/trace3d";
import {
  DIMENSIONS_LABEL,
  FLOW_DIMENSIONS,
  FLOW_FILTERS_LABEL,
  FLOW_LABEL,
  FLOW_TABS_LABEL,
  FLOW_WINDOWS,
  METRO_LEGEND_KINDS,
  METRO_LEGEND_TEXT,
  METRO_LEGEND_TITLE,
  METRO_SCENE_LABEL,
  NEEDS_WEBGL,
  NO_FLOW_TASKS,
  ORBITAL_SCENE_LABEL,
  STATE_WORDS,
  TOWER_TITLE,
  TRACE_CARD_TEXT,
  TRACE_CARD_TITLE,
  TRACE_SCENE_LABEL,
  WINDOWS_LABEL,
} from "../../view/flow/words";
import { wordKeyedTitle } from "../../view/keys";
import type { Theme } from "../../view/theme";
import { LensStrip } from "../LensStrip";
import { MetroDrawing } from "./MetroDrawing";
import { OrbitalDrawing } from "./OrbitalDrawing";
import { TraceDrawing } from "./TraceDrawing";
import { FlowScene } from "./three/FlowScene";
import type { SceneWiring } from "./three/wiring";

const DIMENSION_KEY = "v";

export interface FlowActions {
  readonly onTab: (tab: FlowTab) => void;
  readonly onFilter: (filter: FlowFilter) => void;
  readonly onTask: (id: string) => void;
  readonly onSelect: () => void;
  readonly onDimension: (dimension: FlowDimension) => void;
  readonly onWindow: (window: FlowWindow) => void;
  readonly onLost: () => void;
}

export interface FlowDrawn3d {
  readonly dimension: FlowDimension;
  readonly webgl: WebGLSupport;
  readonly scene: SceneWiring;
  readonly theme: Theme;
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
  drawn,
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
  readonly drawn: FlowDrawn3d;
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
        <FlowDimensions
          dimension={drawn.dimension}
          webgl={drawn.webgl}
          onDimension={actions.onDimension}
        />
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
          <FlowDrawn
            drawing={drawing}
            window={window}
            chosen={chosen}
            drawn={drawn}
            actions={actions}
          />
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

function FlowDimensions({
  dimension,
  webgl,
  onDimension,
}: {
  readonly dimension: FlowDimension;
  readonly webgl: WebGLSupport;
  readonly onDimension: (dimension: FlowDimension) => void;
}) {
  const missing = webgl === "missing";
  return (
    <fieldset className="segmented flow-dimensions" aria-label={DIMENSIONS_LABEL}>
      {FLOW_DIMENSIONS.map((each) => {
        const needed = missing && each.dimension === "3d";
        return (
          <button
            key={each.dimension}
            type="button"
            aria-pressed={each.dimension === dimension}
            disabled={needed}
            title={needed ? NEEDS_WEBGL : wordKeyedTitle(each.label, DIMENSION_KEY)}
            onClick={() => onDimension(each.dimension)}
          >
            {each.label}
          </button>
        );
      })}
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
  window,
  chosen,
  drawn,
  actions,
}: {
  readonly drawing: FlowDrawing;
  readonly window: FlowWindow;
  readonly chosen: string | null;
  readonly drawn: FlowDrawn3d;
  readonly actions: FlowActions;
}) {
  const { onTask } = actions;
  switch (drawing.tab) {
    case "orbital":
      return (
        <OrbitalDrawn
          drawing={drawing}
          window={window}
          chosen={chosen}
          drawn={drawn}
          actions={actions}
        />
      );
    case "metro":
      return drawn.dimension === "3d" ? (
        <MetroScene
          metro={drawing.metro}
          window={window}
          chosen={chosen}
          drawn={drawn}
          actions={actions}
        />
      ) : (
        <MetroDrawing metro={drawing.metro} chosen={chosen} onTask={onTask} />
      );
    case "trace":
      return drawn.dimension === "3d" ? (
        <TraceScene
          trace={drawing.trace}
          window={window}
          chosen={chosen}
          drawn={drawn}
          actions={actions}
        />
      ) : (
        <TraceDrawing trace={drawing.trace} chosen={chosen} onTask={onTask} />
      );
  }
}

function OrbitalDrawn({
  drawing,
  window,
  chosen,
  drawn,
  actions,
}: {
  readonly drawing: Extract<FlowDrawing, { readonly tab: "orbital" }>;
  readonly window: FlowWindow;
  readonly chosen: string | null;
  readonly drawn: FlowDrawn3d;
  readonly actions: FlowActions;
}) {
  return drawn.dimension === "3d" ? (
    <OrbitalScene
      orbital={drawing.orbital}
      strips={drawing.strips}
      window={window}
      chosen={chosen}
      drawn={drawn}
      actions={actions}
    />
  ) : (
    <OrbitalDrawing orbital={drawing.orbital} chosen={chosen} onTask={actions.onTask} />
  );
}

function OrbitalScene({
  orbital,
  strips,
  window,
  chosen,
  drawn,
  actions,
}: {
  readonly orbital: Orbital;
  readonly strips: OrbitalStrips;
  readonly window: FlowWindow;
  readonly chosen: string | null;
  readonly drawn: FlowDrawn3d;
  readonly actions: FlowActions;
}) {
  const scene = useMemo(
    () => ({ tab: "orbital" as const, orrery: layoutOrbital3d(orbital, strips), window }),
    [orbital, strips, window],
  );
  const card = scene.orrery.cards.get(chosen ?? "");
  return (
    <FlowScene
      scene={scene}
      chosen={chosen}
      label={ORBITAL_SCENE_LABEL}
      theme={drawn.theme}
      wiring={drawn.scene}
      onPick={actions.onTask}
      onLost={actions.onLost}
    >
      <OrbitalLegend />
      {card === undefined ? null : <SpokeCard card={card} />}
    </FlowScene>
  );
}

function OrbitalLegend() {
  return (
    <aside className="flow-legend flow-states">
      <ul>
        {listLegendKinds().map((kind) => (
          <li key={kind.state}>
            <span className="swatch" style={{ background: `var(${kind.token})` }} />
            {kind.label}
          </li>
        ))}
      </ul>
    </aside>
  );
}

function SpokeCard({ card }: { readonly card: Orbital3dCard }) {
  return (
    <aside className="flow-legend flow-card" aria-label={card.label}>
      <div className="flow-card-head">
        <b>{card.label}</b>
        <span className={`flow-state ${card.state}`}>{STATE_WORDS[card.state]}</span>
      </div>
      {card.strip === null ? null : (
        <>
          <p>{TOWER_TITLE}</p>
          <LensStrip strip={card.strip} />
        </>
      )}
    </aside>
  );
}

function MetroScene({
  metro,
  window,
  chosen,
  drawn,
  actions,
}: {
  readonly metro: Metro;
  readonly window: FlowWindow;
  readonly chosen: string | null;
  readonly drawn: FlowDrawn3d;
  readonly actions: FlowActions;
}) {
  const scene = useMemo(
    () => ({ tab: "metro" as const, tunnel: layoutMetro3d(metro), window }),
    [metro, window],
  );
  return (
    <FlowScene
      scene={scene}
      chosen={chosen}
      label={METRO_SCENE_LABEL}
      theme={drawn.theme}
      wiring={drawn.scene}
      onPick={actions.onTask}
      onLost={actions.onLost}
    >
      <MetroLegend />
      {metro.leftOut === null ? null : <p className="flow-note">{metro.leftOut}</p>}
    </FlowScene>
  );
}

function MetroLegend() {
  return (
    <aside className="flow-legend">
      <b>{METRO_LEGEND_TITLE}</b>
      <p>{METRO_LEGEND_TEXT}</p>
      <ul>
        {METRO_LEGEND_KINDS.map((kind) => (
          <li key={kind.token}>
            <span className="swatch" style={{ background: `var(${kind.token})` }} />
            {kind.label}
          </li>
        ))}
      </ul>
    </aside>
  );
}

function TraceScene({
  trace,
  window,
  chosen,
  drawn,
  actions,
}: {
  readonly trace: Trace;
  readonly window: FlowWindow;
  readonly chosen: string | null;
  readonly drawn: FlowDrawn3d;
  readonly actions: FlowActions;
}) {
  const scene = useMemo(
    () => ({ tab: "trace" as const, skyline: layoutTrace3d(trace), window }),
    [trace, window],
  );
  return (
    <FlowScene
      scene={scene}
      chosen={chosen}
      label={TRACE_SCENE_LABEL}
      theme={drawn.theme}
      wiring={drawn.scene}
      onPick={actions.onTask}
      onLost={actions.onLost}
    >
      <TokensCard shares={scene.skyline.shares} />
      {trace.untimed === null ? null : <p className="flow-note">{trace.untimed}</p>}
    </FlowScene>
  );
}

function TokensCard({ shares }: { readonly shares: readonly Trace3dShare[] }) {
  return (
    <aside className="flow-legend flow-tokens">
      <b>{TRACE_CARD_TITLE}</b>
      <p>{TRACE_CARD_TEXT}</p>
      <ul>
        {shares.map((share) => (
          <li key={share.kind}>
            <span
              className="swatch"
              style={{
                background: `var(${share.token})`,
                width: `${Math.max(4, share.percent)}px`,
              }}
            />
            {share.label} {share.percent}%
          </li>
        ))}
      </ul>
    </aside>
  );
}
