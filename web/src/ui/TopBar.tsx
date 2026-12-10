import type { ReactNode } from "react";
import { TOGGLE_SIDEBAR_KEY } from "../control/app-keys";
import { SWITCH_VIEW_KEY } from "../control/flow-keys";
import { findActionKey } from "../control/run-keys";
import type { CentreView } from "../state/flow";
import type { MoreActions, RunAction } from "../state/running";
import { CENTRE_VIEWS, VIEWS_LABEL } from "../view/flow/words";
import { wordKeyedTitle } from "../view/keys";
import type { RunPill } from "../view/sessions";
import { ACTIONS_LABEL, MORE_LABEL, MORE_TITLE, TOGGLE_SIDEBAR_LABEL } from "../view/topBar";
import { Dropdown, type DropdownItem } from "./Dropdown";
import { Icon, type IconName } from "./Icon";

/** Each view's icon in the top bar's switch. */
const VIEW_ICONS: Readonly<Record<CentreView, IconName>> = {
  conversation: "SESSION",
  flow: "FLOW",
};

/** The view the centre shows, `shown`, and what a click on another in the switch does, `onView`. */
export interface TopBarViews {
  readonly shown: CentreView;
  readonly onView: (view: CentreView) => void;
}

/**
 * What the top bar says of the session viewed: its `name`, its running pill while it's `running`,
 * and the pill saying why merges are `held`, while they are.
 */
export interface TopBarStatus {
  readonly name: string;
  readonly running: RunPill | null;
  readonly held: string | null;
}

/**
 * What the top bar's buttons do: the run actions `offered`, taken through `onAct`, those the `⋯`
 * menu lists in `more`, and the sidebar, shown or not, toggled through `onToggleSidebar`.
 */
export interface TopBarActions {
  readonly offered: ReadonlySet<RunAction>;
  readonly more: MoreActions;
  readonly onAct: (action: RunAction) => void;
  readonly sidebarShown: boolean;
  readonly onToggleSidebar: () => void;
}

/**
 * The bar at the top of the centre: `lead`, such as the nav's menu button, the session's name,
 * the switch between the conversation and Flow, `views`, and its `status` pills, then the toolbar
 * of `actions`: Stop run, `triggers`, the `⋯` menu of Stop turn, Reset and, while merges are held,
 * Release hold, and the sidebar toggle, Stop run and Triggers with their labels beside their icons,
 * each with its key said only in its title; on a narrow bar the session's name gives way first.
 */
export function TopBar({
  lead,
  status,
  views,
  actions,
  triggers,
}: {
  readonly lead: ReactNode;
  readonly status: TopBarStatus;
  readonly views: TopBarViews;
  readonly actions: TopBarActions;
  readonly triggers: ReactNode;
}) {
  const stopRun = findActionKey("stopRun");
  return (
    <header className="topbar">
      {lead}
      <h1>{status.name}</h1>
      <ViewSwitch views={views} />
      {status.running === null ? null : (
        <span
          className="pill running"
          role="status"
          aria-label={status.running.title}
          title={status.running.title}
        >
          <span className="dot" />
          {status.running.words}
        </span>
      )}
      {status.held === null ? null : <span className="pill warn">{status.held}</span>}
      <div className="topbar-actions" role="toolbar" aria-label={ACTIONS_LABEL}>
        <button
          type="button"
          className="btn"
          title={wordKeyedTitle(stopRun.description, stopRun.key)}
          disabled={!actions.offered.has("stopRun")}
          onClick={() => actions.onAct("stopRun")}
        >
          <Icon name="STOP" />
          {stopRun.label}
        </button>
        {triggers}
        <MoreMenu actions={actions} />
        <button
          type="button"
          className="btn btn-ghost"
          aria-label={TOGGLE_SIDEBAR_LABEL}
          aria-pressed={actions.sidebarShown}
          title={wordKeyedTitle(TOGGLE_SIDEBAR_LABEL, TOGGLE_SIDEBAR_KEY)}
          onClick={actions.onToggleSidebar}
        >
          <Icon name="PANEL" />
        </button>
      </div>
    </header>
  );
}

/**
 * The segmented switch between the conversation and Flow, each its icon and label, said in its
 * tooltip with `alt+v`, the view `views.shown` pressed; a click told to `views.onView`.
 */
function ViewSwitch({ views }: { readonly views: TopBarViews }) {
  return (
    <fieldset className="views" aria-label={VIEWS_LABEL}>
      {CENTRE_VIEWS.map(({ view, label }) => (
        <button
          key={view}
          type="button"
          aria-pressed={view === views.shown}
          title={wordKeyedTitle(label, SWITCH_VIEW_KEY)}
          onClick={() => views.onView(view)}
        >
          <Icon name={VIEW_ICONS[view]} />
          {label}
        </button>
      ))}
    </fieldset>
  );
}

/**
 * The `⋯` menu of the actions `actions.more` lists, each enabled while `actions` offers it, the
 * button as `actions.more` says.
 */
function MoreMenu({ actions }: { readonly actions: TopBarActions }) {
  const items = actions.more.actions.map((action): DropdownItem => {
    const { label, key, description } = findActionKey(action);
    return {
      id: action,
      label,
      title: description,
      key,
      disabled: !actions.offered.has(action),
      act: () => actions.onAct(action),
    };
  });
  return (
    <Dropdown
      name={MORE_LABEL}
      button={{
        content: "⋯",
        className: "btn btn-icon btn-ghost",
        title: MORE_TITLE,
        label: MORE_LABEL,
      }}
      items={items}
      enabled={actions.more.enabled}
    />
  );
}
