import { useId } from "react";
import type { AgentRef } from "../protocol";
import type { Workspace } from "../state/app";
import { LIST_HINT, MUST_PICK_HINT, WORKSPACES_TITLE, workspaceLabel } from "../view/workspaces";

/**
 * The workspace picker, a modal listing `workspaces`, each with the `agents` running in it, the
 * row `highlighted`, `note` under the list, and the hint saying whether `esc` closes it, as it
 * does once the app is `onWorkspace`. A click on a row picks it, calling `onPick` with its
 * index, and focus moving to a row calls `onHighlight` with its index, so `enter` picks the row
 * focused; the keys are the app's bindings.
 */
export function WorkspacePicker({
  workspaces,
  agents,
  highlighted,
  note,
  onWorkspace,
  onPick,
  onHighlight,
}: {
  readonly workspaces: readonly Workspace[];
  readonly agents: readonly AgentRef[];
  readonly highlighted: number;
  readonly note: string | null;
  readonly onWorkspace: boolean;
  readonly onPick: (index: number) => void;
  readonly onHighlight: (index: number) => void;
}) {
  const titleId = useId();
  return (
    <div className="backdrop">
      <div className="modal picker" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId}>{WORKSPACES_TITLE}</h2>
        <ul className="rows" aria-label={WORKSPACES_TITLE}>
          {workspaces.map((workspace, index) => (
            <li key={workspace.id}>
              <button
                type="button"
                className={index === highlighted ? "row highlighted" : "row"}
                aria-current={index === highlighted ? "true" : undefined}
                onClick={() => onPick(index)}
                onFocus={() => onHighlight(index)}
              >
                {workspaceLabel(workspace, agents)}
              </button>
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
