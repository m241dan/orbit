/** Finding an entry by its id, through an index built once for each array of entries. */

/** What finding an entry reads of one: its id. */
interface Identified {
  readonly id: string | number;
}

/**
 * The entries indexed by id, built once for each array of them: a batch serves each of its
 * repositories as a workspace, and every progress event finds its task, so finding them one by
 * one would cost lookups × entries. The state replaces its arrays whole, so a new array is
 * indexed afresh.
 */
const INDEXES = new WeakMap<readonly Identified[], ReadonlyMap<Identified["id"], Identified>>();

/** `entries` by id, the first of an id winning, as a search through them finds it. */
function mapById<Entry extends Identified>(
  entries: readonly Entry[],
): ReadonlyMap<Entry["id"], Entry> {
  const cached = INDEXES.get(entries);
  if (cached !== undefined) {
    // The index cached for this very array holds only its entries.
    return cached as ReadonlyMap<Entry["id"], Entry>;
  }
  const index = new Map(entries.toReversed().map((entry) => [entry.id, entry]));
  INDEXES.set(entries, index);
  return index;
}

/** The first entry among `entries` whose id is `id`; none for no id or no match. */
export function findById<Entry extends Identified>(
  entries: readonly Entry[],
  id: Entry["id"] | null,
): Entry | null {
  return id === null ? null : (mapById(entries).get(id) ?? null);
}
