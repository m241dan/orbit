import cases from "../link/scenarios.cases.json";
import type { ScenarioChanged } from "../protocol";
import {
  canApproveAll,
  canSendAnswer,
  listDraftIds,
  listScenarioRows,
  putScenario,
  wordAnswerLabel,
  wordScenarioCount,
} from "./scenarios";

function buildScenario(
  id: number,
  approval: string,
  status: string,
  title = `Scenario ${id}`,
): ScenarioChanged {
  return {
    type: "scenario_changed",
    scenario_id: id,
    title,
    sentence: `Given ${id}, then it holds.`,
    author: "planner",
    approval,
    status,
    needs: [],
  };
}

test("a draft failing scenario reads draft · failing, waits for approval, in the error colour", () => {
  expect(
    listScenarioRows([buildScenario(3, "draft", "failing", "A late login is refused")]),
  ).toEqual([
    {
      id: 3,
      label: "S3",
      title: "A late login is refused",
      tooltip: "A late login is refused\nGiven 3, then it holds.",
      state: "draft · failing",
      tone: "error",
      waitsForApproval: true,
      question: null,
    },
  ]);
});

test("an approved passing scenario reads passing, waits for no approval, in the ok colour", () => {
  const [row] = listScenarioRows([buildScenario(1, "approved", "passing")]);

  expect(row?.state).toBe("passing");
  expect(row?.waitsForApproval).toBe(false);
  expect(row?.tone).toBe("ok");
});

test.each(cases.waiting_for_approval.filter(({ status }) => status !== "retired"))(
  "a $approval $status scenario's row offers approval: $waits, as the shared rule says",
  ({ approval, status, waits }) => {
    const [row] = listScenarioRows([buildScenario(1, approval, status)]);

    expect(row?.waitsForApproval).toBe(waits);
  },
);

test.each(["waiting", "disputed"])("a %s scenario has no colour", (status) => {
  expect(listScenarioRows([buildScenario(1, "approved", status)])[0]?.tone).toBeNull();
});

test("a retired scenario has no row, and the rest keep their order", () => {
  const rows = listScenarioRows([
    buildScenario(2, "approved", "waiting"),
    buildScenario(1, "draft", "retired"),
    buildScenario(5, "draft", "waiting"),
  ]);

  expect(rows.map((row) => row.label)).toEqual(["S2", "S5"]);
});

test("the draft ids leave out approved and retired scenarios", () => {
  const scenarios = [
    buildScenario(1, "draft", "waiting"),
    buildScenario(2, "approved", "failing"),
    buildScenario(3, "draft", "retired"),
    buildScenario(4, "draft", "passing"),
  ];

  expect(listDraftIds(scenarios)).toEqual([1, 4]);
});

test("the count says how many drafts wait to be approved, or nothing", () => {
  expect(
    wordScenarioCount([buildScenario(1, "draft", "waiting"), buildScenario(2, "draft", "failing")]),
  ).toBe("2 to approve");
  expect(wordScenarioCount([buildScenario(1, "approved", "waiting")])).toBeNull();
  expect(wordScenarioCount([buildScenario(1, "draft", "retired")])).toBeNull();
  expect(wordScenarioCount([])).toBeNull();
});

test("a row carries its scenario's question", () => {
  const asking = { ...buildScenario(1, "approved", "disputed"), question: "Which second?" };

  expect(listScenarioRows([asking])[0]?.question).toBe("Which second?");
});

test("the count says how many questions wait, beside the drafts, leaving out retired ones", () => {
  const asking = (id: number, status = "disputed"): ScenarioChanged => ({
    ...buildScenario(id, "approved", status),
    question: "Which second?",
  });

  expect(wordScenarioCount([asking(1)])).toBe("1 question");
  expect(wordScenarioCount([asking(1), asking(2)])).toBe("2 questions");
  expect(wordScenarioCount([asking(1), buildScenario(2, "draft", "waiting")])).toBe(
    "1 to approve · 1 question",
  );
  expect(wordScenarioCount([asking(1, "retired")])).toBeNull();
});

test("an answer can be sent only when it isn't blank and fits the limit", () => {
  expect(canSendAnswer("At that second.")).toBe(true);
  expect(canSendAnswer(" \n")).toBe(false);
  expect(canSendAnswer("x".repeat(2000))).toBe(true);
  expect(canSendAnswer("x".repeat(2001))).toBe(false);
  expect(wordAnswerLabel(4)).toBe("Answer to S4");
});

test("all can be approved at once only while two or more drafts wait", () => {
  expect(canApproveAll([])).toBe(false);
  expect(canApproveAll([1])).toBe(false);
  expect(canApproveAll([1, 2])).toBe(true);
});

test("a change to a known scenario replaces it in place, and a new one is appended", () => {
  const held = [buildScenario(1, "draft", "waiting"), buildScenario(2, "draft", "waiting")];
  const approved = buildScenario(1, "approved", "waiting");
  const added = buildScenario(7, "draft", "waiting");

  expect(putScenario(held, approved)).toEqual([approved, held[1]]);
  expect(putScenario(held, added)).toEqual([...held, added]);
});
