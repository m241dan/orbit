/** The approval modal's keys: each choice of the request asked about, and none with none held. */

import { INITIAL_STATE } from "../state/app";
import { ApprovalControl } from "./approval-keys";

function control(): ApprovalControl {
  return new ApprovalControl({ desk: { send: () => true }, dispatch: () => {} });
}

test("with nothing held, no key is bound", () => {
  expect(control().keys(INITIAL_STATE)).toEqual([]);
});

test("a call held binds a and d, by their labels", () => {
  const held = [
    {
      type: "tool_call_held" as const,
      call: 1,
      agent_id: "a1",
      role: "coder",
      server: "github",
      tool: "github__create_issue",
      arguments: {},
    },
  ];

  const keys = control().keys({ ...INITIAL_STATE, held });

  expect(keys.map(({ key, description }) => `${key} ${description}`)).toEqual([
    "a Allow",
    "d Deny",
  ]);
});
