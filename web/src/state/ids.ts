interface Identified {
  readonly id: string | number;
}

/** The state replaces its arrays whole, so each new array is indexed afresh. */
const INDEXES = new WeakMap<readonly Identified[], ReadonlyMap<Identified["id"], Identified>>();

function mapById<Entry extends Identified>(
  entries: readonly Entry[],
): ReadonlyMap<Entry["id"], Entry> {
  const cached = INDEXES.get(entries);
  if (cached !== undefined) {
    return cached as ReadonlyMap<Entry["id"], Entry>;
  }
  const index = new Map(entries.toReversed().map((entry) => [entry.id, entry]));
  INDEXES.set(entries, index);
  return index;
}

export function findById<Entry extends Identified>(
  entries: readonly Entry[],
  id: Entry["id"] | null,
): Entry | null {
  return id === null ? null : (mapById(entries).get(id) ?? null);
}
