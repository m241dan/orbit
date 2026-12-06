/**
 * When triggers fire by hand, as the TUI's `ctrl+g`, `ctrl+d`, `ctrl+u` and `ctrl+a` do in
 * `orbit.tui.view.triggers`, and which the toolbar's Triggers menu offers.
 */

import type { TriggerEntry } from "../protocol";
import { type AppState, isCovered, isPicking } from "./app";

/**
 * A key firing a trigger: its name, the `trigger` it fires, by name, and whether it works while
 * typing in the prompt, as the TUI's does where its prompt doesn't take the key itself.
 */
export interface TriggerKey {
  readonly key: string;
  readonly trigger: string;
  readonly whileTyping: boolean;
}

/**
 * The trigger keys, in the TUI's order; while typing, `ctrl+d` deletes the character after the
 * cursor, `ctrl+u` to the line's start, and `ctrl+a` moves to it, so they fire nothing there.
 */
export const TRIGGER_KEYS: readonly TriggerKey[] = [
  { key: "ctrl+g", trigger: "super-review", whileTyping: true },
  { key: "ctrl+d", trigger: "knowledge-review", whileTyping: false },
  { key: "ctrl+u", trigger: "knowledge-sweep", whileTyping: false },
  { key: "ctrl+a", trigger: "overview", whileTyping: false },
];

/** A trigger key bound, with the `label` of its trigger, which the footer shows it by. */
export interface BoundTrigger extends TriggerKey {
  readonly label: string;
}

/** Whether triggers fire in `state`: while it views a session with no picker or cover over it. */
export function isFiring(state: AppState): boolean {
  return state.place.session !== null && !isPicking(state) && !isCovered(state);
}

/**
 * The trigger keys bound in `state`, while triggers fire there: those whose trigger the Catalog
 * lists, labelled as it labels them, so a key whose trigger or roles are disabled is left out.
 */
export function findTriggerKeys(state: AppState): BoundTrigger[] {
  if (!isFiring(state)) {
    return [];
  }
  const labels = new Map(state.triggers.map((entry) => [entry.name, entry.label]));
  return TRIGGER_KEYS.flatMap((each) => {
    const label = labels.get(each.trigger);
    return label === undefined ? [] : [{ ...each, label }];
  });
}

/** The triggers the user can fire by hand in `state`, in the Catalog's order: its manual ones. */
export function listManualTriggers(state: AppState): TriggerEntry[] {
  return state.triggers.filter((entry) => entry.manual);
}
