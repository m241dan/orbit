import type { ScenarioChanged } from "../../protocol";
import { makeScenario } from "../../testing/flow";
import { buildScenarioIndex, findTaskScenarios, NO_SCENARIOS } from "./scenarioGate";

function findGate(taskId: string, scenarios: readonly ScenarioChanged[]): string {
  return findTaskScenarios(buildScenarioIndex(scenarios), taskId).gate;
}

function listIds(taskId: string, scenarios: readonly ScenarioChanged[]): number[] {
  return findTaskScenarios(buildScenarioIndex(scenarios), taskId).scenarios.map(
    (each) => each.scenario_id,
  );
}

test.each<[string, ScenarioChanged[], string]>([
  ["no scenarios", [], "none"],
  ["only a waiting one", [makeScenario(1, "waiting", ["7"])], "waiting"],
  [
    "one waiting and one passing",
    [makeScenario(1, "waiting", ["7"]), makeScenario(2, "passing", ["7"])],
    "waiting",
  ],
  ["one failing", [makeScenario(1, "failing", ["7"])], "failing"],
  [
    "a failing one beside a waiting one",
    [makeScenario(1, "waiting", ["7"]), makeScenario(2, "failing", ["7"])],
    "failing",
  ],
  [
    "all passing",
    [makeScenario(1, "passing", ["7"]), makeScenario(2, "passing", ["3", "7"])],
    "passing",
  ],
  ["only retired", [makeScenario(1, "retired", ["7"])], "none"],
  ["only a disputed one", [makeScenario(1, "disputed", ["7"])], "failing"],
  [
    "a disputed one",
    [makeScenario(1, "passing", ["7"]), makeScenario(2, "disputed", ["7"])],
    "failing",
  ],
  ["a failing draft", [makeScenario(1, "failing", ["7"], { approval: "draft" })], "failing"],
  [
    "a retired failing one beside a passing one",
    [makeScenario(1, "retired", ["7"]), makeScenario(2, "passing", ["7"])],
    "passing",
  ],
  ["only scenarios needing other tasks", [makeScenario(1, "failing", ["3"])], "none"],
])("with %s, the task's scenario gate is %s", (_, scenarios, gate) => {
  expect(findGate("7", scenarios)).toBe(gate);
});

test("a session has scenarios while any isn't retired", () => {
  expect(buildScenarioIndex([]).shown).toBe(false);
  expect(buildScenarioIndex([makeScenario(1, "retired", [])]).shown).toBe(false);
  expect(
    buildScenarioIndex([makeScenario(1, "retired", []), makeScenario(2, "waiting", [])]).shown,
  ).toBe(true);
});

test("a task's scenarios are the unretired ones needing it, in order", () => {
  const scenarios = [
    makeScenario(1, "passing", ["7"]),
    makeScenario(2, "retired", ["7"]),
    makeScenario(3, "waiting", ["3"]),
    makeScenario(4, "failing", ["3", "7"]),
  ];

  expect(listIds("7", scenarios)).toEqual([1, 4]);
});

test("a task several scenarios need gets each of them once, in the list's order", () => {
  const scenarios = [
    makeScenario(5, "waiting", ["7", "3"]),
    makeScenario(2, "passing", ["7", "7"]),
    makeScenario(9, "failing", ["3", "7"]),
  ];

  expect(listIds("7", scenarios)).toEqual([5, 2, 9]);
  expect(listIds("3", scenarios)).toEqual([5, 9]);
});

test("retired scenarios are absent from every task's entry", () => {
  const index = buildScenarioIndex([
    makeScenario(1, "retired", ["7", "8"]),
    makeScenario(2, "waiting", ["7"]),
  ]);

  expect([...index.tasks.keys()]).toEqual(["7"]);
  expect(index.tasks.get("7")?.scenarios.map((each) => each.scenario_id)).toEqual([2]);
  expect(findTaskScenarios(index, "8")).toEqual({ scenarios: [], gate: "none" });
});

test("with no scenarios, the index shows none and every task's gate is none", () => {
  expect(NO_SCENARIOS).toEqual(buildScenarioIndex([]));
  expect(findTaskScenarios(NO_SCENARIOS, "7")).toEqual({ scenarios: [], gate: "none" });
});
