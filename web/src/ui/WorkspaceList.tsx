import type { Workspace } from "../state/app";
import { NO_WORKSPACES_NOTE, READ_ONLY_NOTE, WORKSPACES_TITLE } from "../view/workspaces";

/** The workspaces the control plane serves, each with its path and whether it's read-only. */
export function WorkspaceList({ workspaces }: { readonly workspaces: readonly Workspace[] }) {
  if (workspaces.length === 0) {
    return <p className="status-text">{NO_WORKSPACES_NOTE}</p>;
  }
  return (
    <ul className="workspaces" aria-label={WORKSPACES_TITLE}>
      {workspaces.map((workspace) => (
        <li key={workspace.id}>
          <span className="label">{workspace.label}</span>
          {workspace.path === null ? null : <span className="path">{workspace.path}</span>}
          {workspace.readOnly ? <span className="mark">{READ_ONLY_NOTE}</span> : null}
        </li>
      ))}
    </ul>
  );
}
