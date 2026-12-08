import type { ReactNode } from "react";
import { findActionKey, MORE_ACTIONS } from "../control/run-keys";
import type { RunAction } from "../state/running";
import { Dropdown, type DropdownItem } from "./Dropdown";
import { Kbd, wordKeyedTitle } from "./Kbd";
import { Icon } from "./NavLists";

/** The label of the top bar's toolbar, holding its actions. */
export const ACTIONS_LABEL = "Actions";

/** The label of the `⋯` button and of the menu it opens. */
export const MORE_LABEL = "More actions";

/** The label of the button hiding the right panel, or showing it again, as `ctrl+b` does. */
export const TOGGLE_PANEL_LABEL = "Toggle panel";

/** The key hiding the right panel, or showing it again. */
const TOGGLE_PANEL_KEY = "ctrl+b";

const STOP_PATH = "M6 6h12v12H6z";
const PANEL_PATH = "M3 5h18v14H3zM15 5v14";

/**
 * What the top bar says of the session viewed: its `name`, what it's doing while it `running`, and
 * the pill saying why merges are `held`, while they are.
 */
export interface TopBarStatus {
  readonly name: string;
  readonly running: string | null;
  readonly held: string | null;
}

/**
 * What the top bar's buttons do: the run actions `offered`, taken through `onAct`, and the right
 * panel, `shown` or not, toggled through `onTogglePanel`.
 */
export interface TopBarActions {
  readonly offered: ReadonlySet<RunAction>;
  readonly onAct: (action: RunAction) => void;
  readonly panelShown: boolean;
  readonly onTogglePanel: () => void;
}

/**
 * The bar at the top of the centre: `lead`, such as the nav's menu button, the session's name and
 * its `status` pills, then the toolbar of `actions`: Stop run, `triggers`, the `⋯` menu of Stop
 * turn, Reset and, while merges are held, Release hold, and the panel toggle.
 */
export function TopBar({
  lead,
  status,
  actions,
  triggers,
}: {
  readonly lead: ReactNode;
  readonly status: TopBarStatus;
  readonly actions: TopBarActions;
  readonly triggers: ReactNode;
}) {
  const stopRun = findActionKey("stopRun");
  return (
    <header className="topbar">
      {lead}
      <h1>{status.name}</h1>
      {status.running === null ? null : (
        <span className="pill running">
          <span className="dot" />
          {status.running}
        </span>
      )}
      {status.held === null ? null : <span className="pill warn">{status.held}</span>}
      <span className="spacer" />
      <div className="topbar-actions" role="toolbar" aria-label={ACTIONS_LABEL}>
        <button
          type="button"
          className="btn"
          title={wordKeyedTitle(stopRun.description, stopRun.key)}
          disabled={!actions.offered.has("stopRun")}
          onClick={() => actions.onAct("stopRun")}
        >
          <Icon path={STOP_PATH} />
          {stopRun.label}
          <Kbd name={stopRun.key} />
        </button>
        {triggers}
        <MoreMenu held={status.held !== null} actions={actions} />
        <button
          type="button"
          className="btn btn-ghost"
          aria-label={TOGGLE_PANEL_LABEL}
          aria-pressed={actions.panelShown}
          title={wordKeyedTitle(TOGGLE_PANEL_LABEL, TOGGLE_PANEL_KEY)}
          onClick={actions.onTogglePanel}
        >
          <Icon path={PANEL_PATH} />
          <Kbd name={TOGGLE_PANEL_KEY} />
        </button>
      </div>
    </header>
  );
}

/**
 * The `⋯` menu of Stop turn, Reset and, while merges are `held`, Release hold, each enabled while
 * `actions` offers it, the button while any is.
 */
function MoreMenu({ held, actions }: { readonly held: boolean; readonly actions: TopBarActions }) {
  const items = MORE_ACTIONS.filter((action) => held || action !== "release").map(
    (action): DropdownItem => {
      const { label, key, description } = findActionKey(action);
      return {
        id: action,
        label,
        title: description,
        key,
        disabled: !actions.offered.has(action),
        act: () => actions.onAct(action),
      };
    },
  );
  return (
    <Dropdown
      name={MORE_LABEL}
      button={{
        content: "⋯",
        className: "btn btn-icon btn-ghost",
        title: "More: stop turn, reset, release hold",
        label: MORE_LABEL,
      }}
      items={items}
      enabled={items.some((item) => !item.disabled)}
    />
  );
}
