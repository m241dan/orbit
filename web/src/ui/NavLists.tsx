import { type ReactNode, useId, useState } from "react";
import type { BatchPart } from "../view/nav";
import { DELETE_LABEL, NEW_SESSION_LABEL, RENAME_LABEL, SESSIONS_TITLE } from "../view/sessions";
import { ADD_PATH_LABEL, REMOVE_LABEL, WORKSPACES_TITLE } from "../view/workspaces";

/** What the workspace switcher says before a workspace is open. */
export const CHOOSE_WORKSPACE = "Choose a workspace";
/** The workspace switcher's title, with the key doing what it does. */
export const SWITCH_TITLE = "Switch workspace (alt+w)";
/** The label of the button searching the sessions, as `ctrl+p` does. */
export const SEARCH_LABEL = "Search sessions";
/** The title of the nav's batches. */
export const BATCHES_TITLE = "Batches";
/** What the nav's Batches say while there are none. */
export const NO_BATCHES = "No batches yet.";
/** What the status dot of a workspace with agents running in it says. */
export const RUNNING_LABEL = "Agents running";

/** A session the nav lists: its name, whether it's active and viewed, and what it can do. */
export interface NavSession {
  readonly id: string;
  readonly name: string;
  readonly active: boolean;
  readonly viewed: boolean;
  readonly openable: boolean;
  readonly renamable: boolean;
  readonly deletable: boolean;
}

/** The sessions the nav lists, the note under their heading, and whether they can be searched. */
export interface NavSessions {
  readonly rows: readonly NavSession[];
  readonly note: string | null;
  readonly searchable: boolean;
}

/** A workspace the nav lists: its label, its avatar's initials and hue, and whether agents run. */
export interface NavWorkspace {
  readonly id: string;
  readonly label: string;
  readonly initials: string;
  readonly hue: number;
  readonly running: boolean;
}

/** A batch the nav lists: its name, its count of repositories done, and its progress bar's parts. */
export interface NavBatch {
  readonly name: string;
  readonly count: string;
  readonly parts: readonly BatchPart[];
}

/** The workspace open, with its avatar's initials, as the switcher shows it. */
export interface NavCurrent {
  readonly label: string;
  readonly path: string | null;
  readonly initials: string;
}

/**
 * What the nav lists: the workspace open, if one is, its sessions, none before it's open, the
 * workspaces and the batches; and whether something covers them, as a picker does.
 */
export interface NavLists {
  readonly current: NavCurrent | null;
  readonly sessions: NavSessions | null;
  readonly workspaces: readonly NavWorkspace[];
  readonly batches: readonly NavBatch[];
  readonly covered: boolean;
}

/** What the nav's lists do: each opens what the pickers' rows and keys open. */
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

/** An item of a row's menu: what it says, what it does, and whether it's disabled. */
interface MenuItem {
  readonly label: string;
  readonly act: () => void;
  readonly disabled: boolean;
}

/**
 * The nav's lists under the brand, as `lists` says, doing what `actions` says: the workspace
 * switcher, `New session` and searching once a session is viewed, the sessions, the workspaces
 * and the batches; inert while they're covered, as by a picker.
 */
export function NavListing({
  lists,
  actions,
}: {
  readonly lists: NavLists;
  readonly actions: NavListActions;
}) {
  const [menu, setMenu] = useState<string | null>(null);
  const menus = { open: menu, onMenu: setMenu };
  return (
    <div className="nav-lists" inert={lists.covered}>
      <Switcher current={lists.current} onSwitch={actions.onSwitch} />
      {lists.sessions === null ? null : (
        <SessionsList sessions={lists.sessions} actions={actions} menus={menus} />
      )}
      <WorkspacesList workspaces={lists.workspaces} actions={actions} menus={menus} />
      <BatchesList batches={lists.batches} onBatch={actions.onBatch} />
    </div>
  );
}

/** Which row's menu is open, if one is, and what opens another or closes it. */
interface Menus {
  readonly open: string | null;
  readonly onMenu: (key: string | null) => void;
}

/** The workspace switcher, saying the workspace `current`, or to choose one; a click `onSwitch`es. */
function Switcher({
  current,
  onSwitch,
}: {
  readonly current: NavCurrent | null;
  readonly onSwitch: () => void;
}) {
  return (
    <button type="button" className="workspace-switch" title={SWITCH_TITLE} onClick={onSwitch}>
      <span className="ws-icon" aria-hidden="true">
        {current?.initials ?? "+"}
      </span>
      <span className="ws-text">
        <span className="ws-name">{current?.label ?? CHOOSE_WORKSPACE}</span>
        {current?.path ? <span className="ws-sub">{current.path}</span> : null}
      </span>
      <Icon path="M6 9l6 6 6-6" />
    </button>
  );
}

/** A section of the nav titled `title`, with `kbd` beside it if any, holding `children`. */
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
        {kbd === undefined ? null : <kbd>{kbd}</kbd>}
      </h2>
      {children}
    </div>
  );
}

/**
 * `New session` and searching, while `sessions` can be searched, then the sessions, the note
 * under their heading and each row with its menu, doing what `actions` says.
 */
function SessionsList({
  sessions,
  actions,
  menus,
}: {
  readonly sessions: NavSessions;
  readonly actions: NavListActions;
  readonly menus: Menus;
}) {
  return (
    <>
      {sessions.searchable ? <SessionButtons actions={actions} /> : null}
      <Section title={SESSIONS_TITLE} kbd="ctrl+p">
        {sessions.note === null ? null : (
          <p className="nav-note" role="alert">
            {sessions.note}
          </p>
        )}
        <ul className="nav-rows">
          {sessions.rows.map((row) => (
            <SessionItem key={row.id} row={row} actions={actions} menus={menus} />
          ))}
        </ul>
      </Section>
    </>
  );
}

/** `New session` and the button searching the sessions, doing what `actions` says. */
function SessionButtons({ actions }: { readonly actions: NavListActions }) {
  return (
    <div className="nav-buttons">
      <button type="button" className="btn" onClick={actions.onNewSession}>
        <Icon path="M12 5v14M5 12h14" />
        {NEW_SESSION_LABEL}
      </button>
      <button
        type="button"
        className="btn btn-icon"
        aria-label={SEARCH_LABEL}
        title={`${SEARCH_LABEL} (ctrl+p)`}
        onClick={actions.onSearch}
      >
        <Icon path="M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14zM20 20l-4-4" />
      </button>
    </div>
  );
}

/** The session `row`, picked by a click, with its menu of Rename and Delete. */
function SessionItem({
  row,
  actions,
  menus,
}: {
  readonly row: NavSession;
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
        <Icon path="M4 5h16v11H9l-5 4z" />
        <span className="label">{row.name}</span>
        {row.active ? <ActivePill /> : null}
      </button>
      <RowMenu name={row.name} menuKey={`session ${row.id}`} items={items} menus={menus} />
    </li>
  );
}

/** The pill marking the workspace's active session. */
function ActivePill() {
  return (
    <span className="pill running">
      <span className="dot" />
      active
    </span>
  );
}

/** The workspaces, each with its menu of Remove, then `Add a path or URL…`, doing what `actions` says. */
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
    <Section title={WORKSPACES_TITLE} kbd="alt+w">
      <ul className="nav-rows">
        {workspaces.map((workspace) => (
          <WorkspaceItem key={workspace.id} workspace={workspace} actions={actions} menus={menus} />
        ))}
        <li className="nav-row">
          <button type="button" className="nav-item nav-add" onClick={actions.onAdd}>
            <Icon path="M12 5v14M5 12h14" />
            <span className="label">{ADD_PATH_LABEL}</span>
          </button>
        </li>
      </ul>
    </Section>
  );
}

/** The `workspace`'s row, opening its session picker on a click, with its menu of Remove. */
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

/** The `batches`, each with its count and progress bar, `onBatch` opening its view; or none yet. */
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

/** The `batch`'s row, its count beside its name and its progress bar under it. */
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
        onClick={() => onBatch(batch.name)}
      >
        <Icon path="M12 3l9 5-9 5-9-5zM3 13l9 5 9-5" />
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

/**
 * The `⋯` button of the row `name`, keyed `menuKey` among `menus`, opening its menu of `items`;
 * choosing one closes the menu and does it.
 */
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
        aria-label={`Actions for ${name}`}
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

/** A line icon drawn along `path`, hidden from assistive technology. */
export function Icon({ path }: { readonly path: string }) {
  return (
    <svg className="ico" viewBox="0 0 24 24" aria-hidden="true">
      <path d={path} />
    </svg>
  );
}
