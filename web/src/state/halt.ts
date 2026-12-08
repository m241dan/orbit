/**
 * Whether the session viewed is halted because storage failed, as
 * `orbit.tui.view.storage.StorageHalt` follows it: why, and whether the halt's modal is open.
 */

/** Whether the halt's modal shows, or the user closed it, leaving its banner over the composer. */
export type HaltModal = "open" | "closed";

/** The session running, or halted for `explanation`, its modal `modal`. */
export type StorageHalt =
  | { readonly kind: "running" }
  | { readonly kind: "halted"; readonly explanation: string; readonly modal: HaltModal };

/** The session running, not halted. */
export const NOT_HALTED: StorageHalt = { kind: "running" };

/**
 * The session halted for `explanation`, its modal open, or showing `explanation` in place of
 * what it showed if it was open already.
 */
export function haltStorage(explanation: string): StorageHalt {
  return { kind: "halted", explanation, modal: "open" };
}

/** `halt` with its modal closed, the session still halted; as it is while it's running. */
export function closeHaltModal(halt: StorageHalt): StorageHalt {
  return halt.kind === "halted" ? { ...halt, modal: "closed" } : halt;
}

/** The halt a Snapshot's `storage_halt` says: halted for its explanation, or running for none. */
export function readHalt(storageHalt: string | null | undefined): StorageHalt {
  return storageHalt == null ? NOT_HALTED : haltStorage(storageHalt);
}

/** Why `halt` holds the session, its explanation, while its modal is open; else none. */
export function findHaltModal(halt: StorageHalt): string | null {
  return halt.kind === "halted" && halt.modal === "open" ? halt.explanation : null;
}
