/** The consultations and agents' calls held for approval: their wording, choices and queue. */

import type { ApprovalRequested, ToolCallHeld } from "../protocol";
import {
  APPROVAL_TITLE,
  askHeld,
  askHeldCard,
  buildDecision,
  dropHeld,
  followHeld,
  listHeldChoices,
  NOTHING_HELD,
  nameHeld,
  placeHeld,
  queueHeld,
  showArguments,
  TOOL_CALL_TITLE,
  tellDecided,
  tellHeld,
  wordMoreHeld,
} from "./approvals";

function request(consultation: number, asked = 6): ApprovalRequested {
  return {
    type: "approval_requested",
    consultation,
    asker: "planner",
    consultant: "experimenter",
    title: "Check X",
    asked,
  };
}

function call(
  number: number,
  args: Record<string, unknown> = { title: "Flaky test" },
): ToolCallHeld {
  return {
    type: "tool_call_held",
    call: number,
    agent_id: "agent-1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: args,
  };
}

test("a consultation is asked about with its asker, consultant, title and count", () => {
  expect(nameHeld(request(1))).toBe(APPROVAL_TITLE);
  expect(askHeld(request(1))).toBe(
    "The planner wants to ask the experimenter: 'Check X'. It has asked 6 times this hour.",
  );
  expect(askHeld(request(1, 1))).toContain("It has asked 1 time this hour.");
  expect(listHeldChoices(request(1)).map(({ key, label }) => `${key} ${label}`)).toEqual([
    "a Allow",
    "h Allow for the rest of the hour",
    "d Deny",
  ]);
});

test("a held call is asked about with its role, tool and arguments", () => {
  expect(nameHeld(call(1))).toBe(TOOL_CALL_TITLE);
  expect(askHeld(call(1))).toBe(
    'The coder wants to call github__create_issue with {"title": "Flaky test"}.',
  );
  expect(listHeldChoices(call(1)).map(({ key }) => key)).toEqual(["a", "d"]);
});

test("long arguments are cut short and short ones kept, a space after each comma and colon", () => {
  const shown = showArguments({
    title: "t".repeat(100),
    labels: ["bug", 2, null, true],
    body: { text: "b".repeat(80) },
  });

  expect(shown).toBe(
    `{"title": "${"t".repeat(59)}…", "labels": ["bug", 2, null, true], ` +
      `"body": "{\\"text\\": \\"${"b".repeat(49)}…"}`,
  );
});

test("a decision on a consultation is sent as it is", () => {
  expect(buildDecision(request(3), "allow_hour")).toEqual({
    type: "decide_approval",
    consultation: 3,
    decision: "allow_hour",
  });
});

test("a call is allowed only by allow", () => {
  expect(buildDecision(call(2), "allow")).toEqual({
    type: "decide_tool_call",
    call: 2,
    decision: "allow",
  });
  expect(buildDecision(call(2), "allow_hour")).toEqual({
    type: "decide_tool_call",
    call: 2,
    decision: "deny",
  });
});

test("a consultation and a call of the same number are told apart", () => {
  expect(tellHeld(request(1))).not.toBe(tellHeld(call(1)));
  expect(tellDecided({ type: "tool_call_decided", call: 1, decision: "expired" })).toBe(
    tellHeld(call(1)),
  );
  expect(tellDecided({ type: "approval_decided", consultation: 1, decision: "deny" })).toBe(
    tellHeld(request(1)),
  );
});

test("each is queued once, in the order held", () => {
  const queue = [request(1), call(1), request(1), call(1)].reduce(queueHeld, NOTHING_HELD);

  expect(queue).toEqual([request(1), call(1)]);
});

test("dropping one leaves the rest in order", () => {
  expect(dropHeld([request(1), call(1), request(2)], tellHeld(call(1)))).toEqual([
    request(1),
    request(2),
  ]);
});

test("following those held keeps the one asked first if it's still held", () => {
  expect(followHeld([request(2), request(1)], [request(1), request(2), call(1)])).toEqual([
    request(2),
    request(1),
    call(1),
  ]);
});

test("following those held drops the one asked once it isn't", () => {
  expect(followHeld([request(1)], [request(2), request(3)])).toEqual([request(2), request(3)]);
  expect(followHeld(NOTHING_HELD, [])).toEqual([]);
});

test("an argument with no JSON of its own shows as null", () => {
  expect(showArguments({ missing: undefined })).toBe('{"missing": null}');
});

test.each([
  [1, "shown", "card"],
  [0.5, "shown", "card"],
  [0.4, "shown", "card and modal"],
  [0, "shown", "card and modal"],
  [1, "hidden", "card and modal"],
] as const)("a card %s in view with the conversation %s shows as %s", (ratio, view, show) => {
  expect(placeHeld(ratio, view)).toBe(show);
});

test("a held call's card asks who wants to call what, its arguments apart", () => {
  expect(askHeldCard(call(1))).toEqual({
    question: "The coder wants to call github__create_issue with:",
    input: '{"title": "Flaky test"}',
  });
});

test("a consultation's card asks as the modal does, with no input", () => {
  expect(askHeldCard(request(1))).toEqual({ question: askHeld(request(1)), input: null });
});

test("the card counts those waiting after the one it asks about, and says nothing of none", () => {
  expect(wordMoreHeld(0)).toBe("");
  expect(wordMoreHeld(2)).toBe("+2 more");
});
