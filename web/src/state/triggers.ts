import type { TriggerEntry } from "../protocol";
import { type AppState, isPageOpen } from "./app";

export interface TriggerKey {
  readonly key: string;
  readonly trigger: string;
  readonly whileTyping: boolean;
}

export const TRIGGER_KEYS: readonly TriggerKey[] = [
  { key: "ctrl+g", trigger: "super-review", whileTyping: true },
  { key: "ctrl+d", trigger: "knowledge-review", whileTyping: false },
  { key: "ctrl+u", trigger: "knowledge-sweep", whileTyping: false },
  { key: "ctrl+a", trigger: "overview", whileTyping: false },
];

export interface BoundTrigger extends TriggerKey {
  readonly label: string;
}

export function isFiring(state: AppState): boolean {
  return isPageOpen(state);
}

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

export function listManualTriggers(state: AppState): TriggerEntry[] {
  return state.triggers.filter((entry) => entry.manual);
}

export function findTriggerKeyName(trigger: string): string | null {
  return TRIGGER_KEYS.find((each) => each.trigger === trigger)?.key ?? null;
}
