import type { Workspace } from "../state/app";

/** The workspaces the control plane serves, each with its path and whether it's read-only. */
export function WorkspaceList({ workspaces }: { readonly workspaces: readonly Workspace[] }) {
  if (workspaces.length === 0) {
    return <p className="status-text">No workspaces are served.</p>;
  }
  return (
    <ul className="workspaces" aria-label="Workspaces">
      {workspaces.map((workspace) => (
        <li key={workspace.id}>
          <span className="label">{workspace.label}</span>
          {workspace.path === null ? null : <span className="path">{workspace.path}</span>}
          {workspace.readOnly ? <span className="mark">read-only</span> : null}
        </li>
      ))}
    </ul>
  );
}
