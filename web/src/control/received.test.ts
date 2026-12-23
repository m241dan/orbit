import type { CommandAccepted, CommandRefused, EventEnvelope } from "../protocol";
import type { AppEvent } from "../state/app";
import { FakeClock } from "../testing/fakes";
import { receiveEnvelope } from "./received";

const ACCEPTED: CommandAccepted = { type: "command_accepted", command_id: "c1" };

const REFUSED: CommandRefused = {
  type: "command_refused",
  command_id: "c1",
  code: "unknown",
  message: "No such session",
};

function wrapEnvelope(payload: EventEnvelope["payload"], seq = 1): EventEnvelope {
  return { seq, payload };
}

function receive(envelope: EventEnvelope) {
  const told: (["answer", CommandAccepted | CommandRefused] | ["dispatch", AppEvent])[] = [];
  const clock = new FakeClock();
  receiveEnvelope(
    {
      desk: { answer: (outcome) => told.push(["answer", outcome]) },
      dispatch: (event) => told.push(["dispatch", event]),
      clock,
    },
    envelope,
  );
  return { told, at: clock.now() };
}

test.each<[string, CommandAccepted | CommandRefused]>([
  ["an acceptance", ACCEPTED],
  ["a refusal", REFUSED],
])("%s reaches the desk before the state", (_, outcome) => {
  const envelope = wrapEnvelope(outcome);

  const { told, at } = receive(envelope);

  expect(told).toEqual([
    ["answer", outcome],
    ["dispatch", { kind: "received", envelope, at }],
  ]);
});

test("an event that's no outcome reaches only the state, timed by the clock", () => {
  const envelope = wrapEnvelope({ type: "turn_started", turn_id: "t1" }, 7);

  const { told, at } = receive(envelope);

  expect(told).toEqual([["dispatch", { kind: "received", envelope, at }]]);
});
