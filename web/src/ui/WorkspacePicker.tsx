import { useId } from "react";
import type { AgentRef, BatchSummary, WorkspaceCloning } from "../protocol";
import type { Workspace } from "../state/app";
import {
  type DescribedRow,
  describeRow,
  type RowIcon,
  type RowLead,
  RUNNING_LABEL,
} from "../view/nav";
import {
  LIST_HINT,
  listWorkspaceRows,
  MUST_PICK_HINT,
  REMOVE_LABEL,
  WORKSPACES_TITLE,
} from "../view/workspaces";
import { Icon, type IconName } from "./Icon";
import { useFocusFollowingHighlight } from "./rowFocus";

const ICONS: Readonly<Record<RowIcon, IconName>> = {
  batch: "BATCH",
  start: "DOCUMENT",
  add: "PLUS",
};

/** Initials are drawn from an attribute, so they aren't the row's words. */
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
      return <Icon name={ICONS[lead.icon]} />;
  }
}

interface RowActions {
  readonly onPick: (index: number) => void;
  readonly onRemove: (index: number) => void;
  readonly onHighlight: (index: number) => void;
}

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
 * While a row has focus, focus follows the highlight as keys move it, so `enter` and `space` pick
 * the same row.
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
