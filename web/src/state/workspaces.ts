/** Finding a workspace by its id, through an index built once for each array of workspaces. */

/** What finding a workspace reads of one: its id. */
interface Identified {
  readonly id: string;
}

/**
 * The workspaces indexed by id, built once for each array of them: a batch serves each of its
 * repositories as a workspace, so finding them one by one would cost repositories × workspaces.
 * The state replaces its array of workspaces whole, so a new array is indexed afresh.
 */
const WORKSPACE_INDEXES = new WeakMap<readonly Identified[], ReadonlyMap<string, Identified>>();

/** `workspaces` by id, the first of an id winning, as a search through them finds it. */
function mapWorkspaces<Entry extends Identified>(
  workspaces: readonly Entry[],
): ReadonlyMap<string, Entry> {
  const cached = WORKSPACE_INDEXES.get(workspaces);
  if (cached !== undefined) {
    // The index cached for this very array holds only its entries.
    return cached as ReadonlyMap<string, Entry>;
  }
  const index = new Map(workspaces.toReversed().map((workspace) => [workspace.id, workspace]));
  WORKSPACE_INDEXES.set(workspaces, index);
  return index;
}

/** The first workspace among `workspaces` whose id is `id`; none for no id or no match. */
export function findWorkspace<Entry extends Identified>(
  workspaces: readonly Entry[],
  id: string | null,
): Entry | null {
  return id === null ? null : (mapWorkspaces(workspaces).get(id) ?? null);
}
