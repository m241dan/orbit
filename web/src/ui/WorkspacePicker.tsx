import { useId } from "react";
import type { AgentRef, BatchSummary, WorkspaceCloning } from "../protocol";
import type { Workspace } from "../state/app";
import { wordBatch } from "../view/batches";
import { START_BATCH_LABEL } from "../view/batchStart";
import { findHue, findInitials } from "../view/nav";
import {
  ADD_PATH_LABEL,
  cloneLabel,
  LIST_HINT,
  listWorkspaceRows,
  MUST_PICK_HINT,
  REMOVE_LABEL,
  rolesIn,
  WORKSPACES_TITLE,
  type WorkspaceRow,
  workspaceLabel,
} from "../view/workspaces";
import { Icon, RUNNING_LABEL } from "./NavLists";
import { useFocusFollowingHighlight } from "./rowFocus";

/** What leads a row of the picker: a workspace's avatar, a clone's spinner, or an icon. */
type RowLead =
  | { readonly kind: "avatar"; readonly initials: string; readonly hue: number }
  | { readonly kind: "cloning" }
  | { readonly kind: "icon"; readonly path: string };

/**
 * What a row of the picker shows: its key, what leads it and what it says, whether agents run in
 * it, and whether it can be removed.
 */
interface DescribedRow {
  readonly key: string;
  readonly lead: RowLead;
  readonly label: string;
  readonly running: boolean;
  readonly removable: boolean;
}

/** The icons of the rows that aren't workspaces or clones: a batch's, starting one, and adding. */
const ICONS = {
  batch: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
  start: "M7 3h7l5 5v13H7zM14 3v5h5",
  add: "M12 5v14M5 12h14",
} as const;

/** What `row` of the picker shows, a workspace's with the `agents` running in it. */
function describeRow(row: WorkspaceRow<Workspace>, agents: readonly AgentRef[]): DescribedRow {
  const plain = { running: false, removable: false };
  switch (row.kind) {
    case "workspace":
      return {
        key: row.workspace.id,
        lead: {
          kind: "avatar",
          initials: findInitials(row.workspace.label),
          hue: findHue(row.workspace.label),
        },
        label: workspaceLabel(row.workspace, agents),
        running: rolesIn(agents, row.workspace.id).length > 0,
        removable: true,
      };
    case "cloning":
      return {
        key: `cloning ${row.cloning.url}`,
        lead: { kind: "cloning" },
        label: cloneLabel(row.cloning),
        ...plain,
      };
    case "batch":
      return {
        key: `batch ${row.batch.name}`,
        lead: { kind: "icon", path: ICONS.batch },
        label: wordBatch(row.batch),
        ...plain,
      };
    case "start":
      return {
        key: "start",
        lead: { kind: "icon", path: ICONS.start },
        label: START_BATCH_LABEL,
        ...plain,
      };
    case "add":
      return {
        key: "add",
        lead: { kind: "icon", path: ICONS.add },
        label: ADD_PATH_LABEL,
        ...plain,
      };
  }
}

/** What leads a row, as `lead` says; its initials drawn from an attribute, so they aren't its words. */
function Lead({ lead }: { readonly lead: RowLead }) {
  switch (lead.kind) {
    case "avatar":
      return (
        <span
          className={`avatar nav-avatar hue-${lead.hue}`}
          data-initial={lead.initials}
          aria-hidden="true"
        />
      );
    case "cloning":
      return <span className="status running nav-status" aria-hidden="true" />;
    case "icon":
      return <Icon path={lead.path} />;
  }
}

/** What a row of the picker does: picking, removing and highlighting it, by its index. */
interface RowActions {
  readonly onPick: (index: number) => void;
  readonly onRemove: (index: number) => void;
  readonly onHighlight: (index: number) => void;
}

/**
 * The picker's `row` at `index`, tinted while `highlighted`, with its remove button while it can
 * be removed; a click picks it, and focus moving to it highlights it.
 */
function PickerRow({
  row,
  index,
  highlighted,
  onPick,
  onRemove,
  onHighlight,
}: {
  readonly row: DescribedRow;
  readonly index: number;
  readonly highlighted: boolean;
} & RowActions) {
  return (
    <li className="nav-row">
      <button
        type="button"
        className={highlighted ? "row nav-item highlighted" : "row nav-item"}
        aria-current={highlighted ? "true" : undefined}
        onClick={() => onPick(index)}
        onFocus={() => onHighlight(index)}
      >
        <Lead lead={row.lead} />
        <span className="label">{row.label}</span>
        {row.running ? (
          <span className="status running nav-status" role="img" aria-label={RUNNING_LABEL} />
        ) : null}
      </button>
      {row.removable ? (
        <span className="row-actions">
          <button
            type="button"
            className="btn btn-sm btn-ghost row-action"
            onClick={() => onRemove(index)}
          >
            {REMOVE_LABEL}
          </button>
        </span>
      ) : null}
    </li>
  );
}

/**
 * The workspace picker, a quick switcher near the top of the page listing `workspaces`, each with
 * its avatar and the `agents` running in it, a dot while any are, then
 * the clones `cloning` under way, then the `batches`, then `Start a batch from a file…`, then
 * `Add a path or URL…`, the row `highlighted`, `note` under
 * the list, and the hint saying whether `esc` closes it, as it does once the app is
 * `onWorkspace`. A click on a row picks it, calling `onPick` with its index, a click on a
 * workspace's remove button calls `onRemove` with its index, and focus moving to a row calls
 * `onHighlight` with its index; while a row has focus,
 * focus follows the highlight as keys move it, so `enter` and `space` pick the same
 * row; the keys are the app's bindings.
 */
export function WorkspacePicker({
  workspaces,
  cloning,
  batches = [],
  agents,
  highlighted,
  note,
  onWorkspace,
  onPick,
  onRemove,
  onHighlight,
}: {
  readonly workspaces: readonly Workspace[];
  readonly cloning: readonly WorkspaceCloning[];
  readonly batches?: readonly BatchSummary[];
  readonly agents: readonly AgentRef[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly onWorkspace: boolean;
  readonly onPick: (index: number) => void;
  readonly onRemove: (index: number) => void;
  readonly onHighlight: (index: number) => void;
}) {
  const titleId = useId();
  const list = useFocusFollowingHighlight(highlighted);
  return (
    <div className="overlay switching">
      <div className="dialog switcher" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="dialog-head">
          <h2 id={titleId}>{WORKSPACES_TITLE}</h2>
        </div>
        <ul ref={list} className="switcher-rows" aria-label={WORKSPACES_TITLE}>
          {listWorkspaceRows(workspaces, cloning, batches)
            .map((row) => describeRow(row, agents))
            .map((row, index) => (
              <PickerRow
                key={row.key}
                row={row}
                index={index}
                highlighted={index === highlighted}
                onPick={onPick}
                onRemove={onRemove}
                onHighlight={onHighlight}
              />
            ))}
        </ul>
        {note === null ? null : (
          <p className="note switcher-note" role="alert">
            {note}
          </p>
        )}
        <p className="hint switcher-hint">{onWorkspace ? LIST_HINT : MUST_PICK_HINT}</p>
      </div>
    </div>
  );
}
