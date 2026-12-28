import type { ScenarioChanged } from "../../protocol";
import { makeScenario } from "../../testing/flow";
import { findScenarioGate, hasScenarios, listTaskScenarios } from "./scenarioGate";

test.each<[string, ScenarioChanged[], string]>([
  ["no scenarios", [], "none"],
  [
    "one waiting and one passing",
    [makeScenario(1, "waiting", ["7"]), makeScenario(2, "passing", ["7"])],
    "waiting",
  ],
  ["one failing", [makeScenario(1, "failing", ["7"])], "failing"],
  [
    "all passing",
    [makeScenario(1, "passing", ["7"]), makeScenario(2, "passing", ["3", "7"])],
    "passing",
  ],
  ["only retired", [makeScenario(1, "retired", ["7"])], "none"],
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
  expect(findScenarioGate("7", scenarios)).toBe(gate);
});

test("a session has scenarios while any isn't retired", () => {
  expect(hasScenarios([])).toBe(false);
  expect(hasScenarios([makeScenario(1, "retired", [])])).toBe(false);
  expect(hasScenarios([makeScenario(1, "retired", []), makeScenario(2, "waiting", [])])).toBe(true);
});

test("a task's scenarios are the unretired ones needing it, in order", () => {
  const scenarios = [
    makeScenario(1, "passing", ["7"]),
    makeScenario(2, "retired", ["7"]),
    makeScenario(3, "waiting", ["3"]),
    makeScenario(4, "failing", ["3", "7"]),
  ];

  expect(listTaskScenarios("7", scenarios).map((each) => each.scenario_id)).toEqual([1, 4]);
});
