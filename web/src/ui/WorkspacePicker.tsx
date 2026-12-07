import { useId } from "react";
import type { AgentRef, BatchSummary, WorkspaceCloning } from "../protocol";
import type { Workspace } from "../state/app";
import { wordBatch } from "../view/batches";
import { START_BATCH_LABEL } from "../view/batchStart";
import {
  ADD_PATH_LABEL,
  cloneLabel,
  LIST_HINT,
  listWorkspaceRows,
  MUST_PICK_HINT,
  REMOVE_LABEL,
  WORKSPACES_TITLE,
  type WorkspaceRow,
  workspaceLabel,
} from "../view/workspaces";
import { useFocusFollowingHighlight } from "./rowFocus";

/** What a row of the picker shows: its key, what it says, and whether it can be removed. */
interface DescribedRow {
  readonly key: string;
  readonly label: string;
  readonly removable: boolean;
}

/** What `row` of the picker shows, a workspace's with the `agents` running in it. */
function describeRow(row: WorkspaceRow<Workspace>, agents: readonly AgentRef[]): DescribedRow {
  switch (row.kind) {
    case "workspace":
      return {
        key: row.workspace.id,
        label: workspaceLabel(row.workspace, agents),
        removable: true,
      };
    case "cloning":
      return {
        key: `cloning ${row.cloning.url}`,
        label: cloneLabel(row.cloning),
        removable: false,
      };
    case "batch":
      return { key: `batch ${row.batch.name}`, label: wordBatch(row.batch), removable: false };
    case "start":
      return { key: "start", label: START_BATCH_LABEL, removable: false };
    case "add":
      return { key: "add", label: ADD_PATH_LABEL, removable: false };
  }
}

/**
 * The workspace picker, a modal listing `workspaces`, each with the `agents` running in it, then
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
    <div className="backdrop">
      <div className="modal picker" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId}>{WORKSPACES_TITLE}</h2>
        <ul ref={list} className="rows" aria-label={WORKSPACES_TITLE}>
          {listWorkspaceRows(workspaces, cloning, batches)
            .map((row) => describeRow(row, agents))
            .map(({ key, label, removable }, index) => (
              <li key={key}>
                <button
                  type="button"
                  className={index === highlighted ? "row highlighted" : "row"}
                  aria-current={index === highlighted ? "true" : undefined}
                  onClick={() => onPick(index)}
                  onFocus={() => onHighlight(index)}
                >
                  {label}
                </button>
                {removable ? (
                  <span className="row-actions">
                    <button type="button" className="row-action" onClick={() => onRemove(index)}>
                      {REMOVE_LABEL}
                    </button>
                  </span>
                ) : null}
              </li>
            ))}
        </ul>
        {note === null ? null : (
          <p className="note" role="alert">
            {note}
          </p>
        )}
        <p className="hint">{onWorkspace ? LIST_HINT : MUST_PICK_HINT}</p>
      </div>
    </div>
  );
}
