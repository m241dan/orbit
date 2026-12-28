import type { AppState } from "../state/app";
import { type Sent, VIEWING } from "../testing/control";
import type { Command, Sending } from "./desk";
import { ScenarioApproval } from "./scenarios";

const CONNECTED: AppState = { ...VIEWING, link: { kind: "connected", url: "wss://cp/" } };

function makeApproval(state: AppState): { approval: ScenarioApproval; sent: Sent[] } {
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  return { approval: new ScenarioApproval({ desk, read: () => state }), sent };
}

test("approving sends ApproveScenarios with every id given, in one command", () => {
  const { approval, sent } = makeApproval(CONNECTED);

  approval.approve([3, 1, 4]);

  expect(sent).toEqual([[{ type: "approve_scenarios", scenario_ids: [3, 1, 4] }, undefined]]);
});

test("approving no ids sends nothing", () => {
  const { approval, sent } = makeApproval(CONNECTED);

  approval.approve([]);

  expect(sent).toEqual([]);
});

test("approving while the link is down sends nothing", () => {
  const { approval, sent } = makeApproval({
    ...CONNECTED,
    link: { kind: "reconnecting", url: "wss://cp/", since: 0 },
  });

  approval.approve([1]);

  expect(sent).toEqual([]);
});

test("answering sends AnswerScenario with the scenario's id and the text as typed", () => {
  const { approval, sent } = makeApproval(CONNECTED);

  approval.answer(2, " At that second. ");

  expect(sent).toEqual([
    [{ type: "answer_scenario", scenario_id: 2, answer: " At that second. " }, undefined],
  ]);
});

test("a blank or too long answer sends nothing", () => {
  const { approval, sent } = makeApproval(CONNECTED);

  approval.answer(2, "  ");
  approval.answer(2, "x".repeat(2001));

  expect(sent).toEqual([]);
});

test("answering while the link is down sends nothing", () => {
  const { approval, sent } = makeApproval({
    ...CONNECTED,
    link: { kind: "reconnecting", url: "wss://cp/", since: 0 },
  });

  approval.answer(1, "At that second.");

  expect(sent).toEqual([]);
});
