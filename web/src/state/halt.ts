export type HaltModal = "open" | "closed";

export type StorageHalt =
  | { readonly kind: "running" }
  | { readonly kind: "halted"; readonly explanation: string; readonly modal: HaltModal };

export const NOT_HALTED: StorageHalt = { kind: "running" };

export function haltStorage(explanation: string): StorageHalt {
  return { kind: "halted", explanation, modal: "open" };
}

export function closeHaltModal(halt: StorageHalt): StorageHalt {
  return halt.kind === "halted" ? { ...halt, modal: "closed" } : halt;
}

export function readHalt(storageHalt: string | null | undefined): StorageHalt {
  return storageHalt == null ? NOT_HALTED : haltStorage(storageHalt);
}

export function findHaltModal(halt: StorageHalt): string | null {
  return halt.kind === "halted" && halt.modal === "open" ? halt.explanation : null;
}
