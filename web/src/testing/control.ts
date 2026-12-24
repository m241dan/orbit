import type { Binding } from "../control/bindings";
import type { Command, Sending } from "../control/desk";
import { type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";

export type Sent = [Command, Sending | undefined];

export const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

export function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}
