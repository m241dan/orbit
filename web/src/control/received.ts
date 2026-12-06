/** Where each event the control plane sends goes: the desk first for outcomes, then the state. */

import type { Clock } from "../link/clock";
import type { EventEnvelope } from "../protocol";
import type { AppEvent } from "../state/app";
import type { CommandDesk } from "./desk";

/** What an event received reaches: the desk following outcomes, and the state, timed by the clock. */
export interface ReceivedDeps {
  readonly desk: Pick<CommandDesk, "answer">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clock: Pick<Clock, "now">;
}

/**
 * Tell `deps`' desk the outcome `envelope` carries, if it carries one, then its state that
 * `envelope` came, at the time its clock reads.
 */
export function receiveEnvelope(deps: ReceivedDeps, envelope: EventEnvelope): void {
  const payload = envelope.payload;
  if (payload.type === "command_accepted" || payload.type === "command_refused") {
    deps.desk.answer(payload);
  }
  deps.dispatch({ kind: "received", envelope, at: deps.clock.now() });
}
