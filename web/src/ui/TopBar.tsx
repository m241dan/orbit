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

const VIEW_ICONS: Readonly<Record<CentreView, IconName>> = {
  conversation: "SESSION",
  flow: "FLOW",
};

export interface TopBarViews {
  readonly shown: CentreView;
  readonly onView: (view: CentreView) => void;
}

export interface TopBarStatus {
  readonly name: string;
  readonly running: RunPill | null;
  readonly held: string | null;
}

export interface TopBarActions {
  readonly offered: ReadonlySet<RunAction>;
  readonly more: MoreActions;
  readonly onAct: (action: RunAction) => void;
  readonly sidebarShown: boolean;
  readonly onToggleSidebar: () => void;
}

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
