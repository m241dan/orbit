import { memo, type ReactNode, useId, useMemo, useState } from "react";
import { SEARCH_SESSIONS_KEY, SWITCH_WORKSPACE_KEY } from "../control/app-keys";
import type { Clock } from "../link/clock";
import { wordKeyedTitle } from "../view/keys";
import {
  ACTIVE_LABEL,
  BATCHES_TITLE,
  CHOOSE_WORKSPACE,
  type NavBatch,
  type NavCurrent,
  type NavLists,
  type NavSession,
  type NavSessions,
  type NavWorkspace,
  NO_BATCHES,
  RUNNING_LABEL,
  SEARCH_LABEL,
  SWITCH_LABEL,
  wordActionsFor,
} from "../view/nav";
import {
  DELETE_LABEL,
  NEW_SESSION_LABEL,
  RENAME_LABEL,
  SESSIONS_TITLE,
  wordAge,
} from "../view/sessions";
import { ADD_PATH_LABEL, REMOVE_LABEL, WORKSPACES_TITLE } from "../view/workspaces";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { useTicking } from "./ticking";

const AGE_TICK_MS = 60_000;

export interface NavListActions {
  readonly onSwitch: () => void;
  readonly onNewSession: () => void;
  readonly onSearch: () => void;
  readonly onSession: (id: string) => void;
  readonly onRenameSession: (id: string) => void;
  readonly onDeleteSession: (id: string) => void;
  readonly onWorkspace: (id: string) => void;
  readonly onRemoveWorkspace: (id: string) => void;
  readonly onAdd: () => void;
  readonly onBatch: (name: string) => void;
}

interface MenuItem {
  readonly label: string;
  readonly act: () => void;
  readonly disabled: boolean;
}

/**
 * Rendered again only when its props or the open menu change, so a transcript event or a streamed
 * delta renders no row.
 */
export const NavListing = memo(function NavListing({
  lists,
  actions,
  clock,
}: {
  readonly lists: NavLists;
  readonly actions: NavListActions;
  readonly clock: Clock;
}) {
  const [menu, setMenu] = useState<string | null>(null);
  const menus = useMemo(() => ({ open: menu, onMenu: setMenu }), [menu]);
  return (
    <div className="nav-lists" inert={lists.covered}>
      <Switcher current={lists.current} onSwitch={actions.onSwitch} />
      {lists.sessions === null ? null : (
        <SessionsList sessions={lists.sessions} clock={clock} actions={actions} menus={menus} />
      )}
      <WorkspacesList workspaces={lists.workspaces} actions={actions} menus={menus} />
      <BatchesList batches={lists.batches} onBatch={actions.onBatch} />
    </div>
  );
});

interface Menus {
  readonly open: string | null;
  readonly onMenu: (key: string | null) => void;
}

function Switcher({
  current,
  onSwitch,
}: {
  readonly current: NavCurrent | null;
  readonly onSwitch: () => void;
}) {
  return (
    <button
      type="button"
      className="workspace-switch"
      title={wordKeyedTitle(SWITCH_LABEL, SWITCH_WORKSPACE_KEY)}
      onClick={onSwitch}
    >
      <span className="ws-icon" aria-hidden="true">
        {current?.initials ?? "+"}
      </span>
      <span className="ws-text">
        <span className="ws-name">{current?.label ?? CHOOSE_WORKSPACE}</span>
        {current?.path ? <span className="ws-sub">{current.path}</span> : null}
      </span>
      <Icon name="CHEVRON_DOWN" />
    </button>
  );
}

function Section({
  title,
  kbd,
  children,
}: {
  readonly title: string;
  readonly kbd?: string;
  readonly children: ReactNode;
}) {
  const id = useId();
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset groups form fields, and a labelled section would be a landmark beside the page's own.
    <div className="nav-group" role="group" aria-labelledby={id}>
      <h2 className="nav-section">
        <span id={id}>{title}</span>
        {kbd === undefined ? null : <Kbd name={kbd} />}
      </h2>
      {children}
    </div>
  );
}

function SessionsList({
  sessions,
  clock,
  actions,
  menus,
}: {
  readonly sessions: NavSessions;
  readonly clock: Clock;
  readonly actions: NavListActions;
  readonly menus: Menus;
}) {
  useTicking(clock, sessions.rows.some(isAged), AGE_TICK_MS);
  const now = clock.now();
  return (
    <>
      {sessions.searchable ? <SessionButtons actions={actions} /> : null}
      <Section title={SESSIONS_TITLE} kbd={SEARCH_SESSIONS_KEY}>
        {sessions.note === null ? null : (
          <p className="nav-note" role="alert">
            {sessions.note}
          </p>
        )}
        <ul className="nav-rows">
          {sessions.rows.map((row) => (
            <SessionItem key={row.id} row={row} now={now} actions={actions} menus={menus} />
          ))}
        </ul>
      </Section>
    </>
  );
}

function isAged(row: NavSession): boolean {
  return !row.active && row.lastActive !== null;
}

function SessionButtons({ actions }: { readonly actions: NavListActions }) {
  return (
    <div className="nav-buttons">
      <button type="button" className="btn" onClick={actions.onNewSession}>
        <Icon name="PLUS" />
        {NEW_SESSION_LABEL}
      </button>
      <button
        type="button"
        className="btn btn-icon"
        aria-label={SEARCH_LABEL}
        title={wordKeyedTitle(SEARCH_LABEL, SEARCH_SESSIONS_KEY)}
        onClick={actions.onSearch}
      >
        <Icon name="SEARCH" />
      </button>
    </div>
  );
}

function SessionItem({
  row,
  now,
  actions,
  menus,
}: {
  readonly row: NavSession;
  readonly now: number;
  readonly actions: NavListActions;
  readonly menus: Menus;
}) {
  const items: readonly MenuItem[] = [
    { label: RENAME_LABEL, act: () => actions.onRenameSession(row.id), disabled: !row.renamable },
    { label: DELETE_LABEL, act: () => actions.onDeleteSession(row.id), disabled: !row.deletable },
  ];
  return (
    <li className="nav-row">
      <button
        type="button"
        className="nav-item"
        aria-label={row.name}
        aria-current={row.viewed ? "page" : undefined}
        disabled={!row.openable}
        onClick={() => actions.onSession(row.id)}
      >
        <Icon name="SESSION" />
        <span className="label">{row.name}</span>
        {row.active ? <ActivePill /> : <Age lastActive={row.lastActive} now={now} />}
      </button>
      <RowMenu name={row.name} menuKey={`session ${row.id}`} items={items} menus={menus} />
    </li>
  );
}

function Age({ lastActive, now }: { readonly lastActive: string | null; readonly now: number }) {
  const age = wordAge(lastActive, now);
  return age === null ? null : <span className="meta">{age}</span>;
}

function ActivePill() {
  return (
    <span className="pill running">
      <span className="dot" />
      {ACTIVE_LABEL}
    </span>
  );
}

function WorkspacesList({
  workspaces,
  actions,
  menus,
}: {
  readonly workspaces: readonly NavWorkspace[];
  readonly actions: NavListActions;
  readonly menus: Menus;
}) {
  return (
    <Section title={WORKSPACES_TITLE} kbd={SWITCH_WORKSPACE_KEY}>
      <ul className="nav-rows">
        {workspaces.map((workspace) => (
          <WorkspaceItem key={workspace.id} workspace={workspace} actions={actions} menus={menus} />
        ))}
        <li className="nav-row">
          <button type="button" className="nav-item nav-add" onClick={actions.onAdd}>
            <Icon name="PLUS" />
            <span className="label">{ADD_PATH_LABEL}</span>
          </button>
        </li>
      </ul>
    </Section>
  );
}

function WorkspaceItem({
  workspace,
  actions,
  menus,
}: {
  readonly workspace: NavWorkspace;
  readonly actions: NavListActions;
  readonly menus: Menus;
}) {
  const { id, label } = workspace;
  const items = [
    { label: REMOVE_LABEL, act: () => actions.onRemoveWorkspace(id), disabled: false },
  ];
  return (
    <li className="nav-row">
      <button
        type="button"
        className="nav-item"
        aria-label={label}
        onClick={() => actions.onWorkspace(id)}
      >
        <span className={`avatar nav-avatar hue-${workspace.hue}`} aria-hidden="true">
          {workspace.initials}
        </span>
        <span className="label">{label}</span>
        {workspace.running ? (
          <span className="status running nav-status" role="img" aria-label={RUNNING_LABEL} />
        ) : null}
      </button>
      <RowMenu name={label} menuKey={`workspace ${id}`} items={items} menus={menus} />
    </li>
  );
}

function BatchesList({
  batches,
  onBatch,
}: {
  readonly batches: readonly NavBatch[];
  readonly onBatch: (name: string) => void;
}) {
  return (
    <Section title={BATCHES_TITLE}>
      {batches.length === 0 ? (
        <p className="nav-empty">{NO_BATCHES}</p>
      ) : (
        <ul className="nav-rows">
          {batches.map((batch) => (
            <BatchItem key={batch.name} batch={batch} onBatch={onBatch} />
          ))}
        </ul>
      )}
    </Section>
  );
}

function BatchItem({
  batch,
  onBatch,
}: {
  readonly batch: NavBatch;
  readonly onBatch: (name: string) => void;
}) {
  return (
    <li className="nav-batch">
      <button
        type="button"
        className="nav-item"
        aria-label={`${batch.name} ${batch.count}`}
        aria-current={batch.viewed ? "page" : undefined}
        onClick={() => onBatch(batch.name)}
      >
        <Icon name="BATCH" />
        <span className="label">{batch.name}</span>
        <span className="meta">{batch.count}</span>
      </button>
      <div className="progress nav-progress" aria-hidden="true">
        {batch.parts.map((part) => (
          <span
            key={part.tone}
            className={`part-${part.tone}`}
            style={{ width: `${part.share}%` }}
          />
        ))}
      </div>
    </li>
  );
}

function RowMenu({
  name,
  menuKey,
  items,
  menus,
}: {
  readonly name: string;
  readonly menuKey: string;
  readonly items: readonly MenuItem[];
  readonly menus: Menus;
}) {
  const open = menus.open === menuKey;
  const choose = (item: MenuItem) => () => {
    menus.onMenu(null);
    item.act();
  };
  return (
    <div className="nav-menu">
      <button
        type="button"
        className="nav-more"
        aria-label={wordActionsFor(name)}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => menus.onMenu(open ? null : menuKey)}
      >
        ⋯
      </button>
      {open ? (
        <div className="menu-pop" role="menu" aria-label={name}>
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              className="mi"
              role="menuitem"
              disabled={item.disabled}
              onClick={choose(item)}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
