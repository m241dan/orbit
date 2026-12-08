/** The approval modal's keys: each choice of the request asked about, and none with none held. */

import { type AppEvent, INITIAL_STATE } from "../state/app";
import { ApprovalControl } from "./approval-keys";

function control(): ApprovalControl {
  return new ApprovalControl({
    desk: { send: () => true },
    dispatch: () => {},
    inView: () => () => {},
  });
}

test("with nothing held, no key is bound", () => {
  expect(control().keys(INITIAL_STATE)).toEqual([]);
});

const CALL = {
  type: "tool_call_held" as const,
  call: 1,
  agent_id: "a1",
  role: "coder",
  server: "github",
  tool: "github__create_issue",
  arguments: {},
};

test("a call held binds a and d, by their labels", () => {
  const held = [CALL];

  const keys = control().keys({ ...INITIAL_STATE, held });

  expect(keys.map(({ key, description }) => `${key} ${description}`)).toEqual([
    "a Allow",
    "d Deny",
  ]);
});

test("a card placed is measured, and its ratio in view placed as the request it asks about", () => {
  const events: AppEvent[] = [];
  const measured: Element[] = [];
  const approvals = new ApprovalControl({
    desk: { send: () => true },
    dispatch: (event) => events.push(event),
    inView: (element, heard) => {
      measured.push(element);
      heard(0.75);
      return () => {};
    },
  });
  const card = document.createElement("div");

  approvals.place(CALL, card);

  expect(measured).toEqual([card]);
  expect(events).toEqual([{ kind: "heldPlaced", key: "tool_call 1", ratio: 0.75 }]);
});
