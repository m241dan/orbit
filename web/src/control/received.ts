import type { Clock } from "../link/clock";
import type { EventEnvelope } from "../protocol";
import type { AppEvent } from "../state/app";
import type { CommandDesk } from "./desk";

export interface ReceivedDeps {
  readonly desk: Pick<CommandDesk, "answer">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clock: Pick<Clock, "now">;
}

export function receiveEnvelope(deps: ReceivedDeps, envelope: EventEnvelope): void {
  const payload = envelope.payload;
  if (payload.type === "command_accepted" || payload.type === "command_refused") {
    deps.desk.answer(payload);
  }
  deps.dispatch({ kind: "received", envelope, at: deps.clock.now() });
}
