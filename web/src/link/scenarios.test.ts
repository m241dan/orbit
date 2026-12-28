import * as scenarios from "./scenarios";
import { isWaitingForApproval, nameScenario } from "./scenarios";
import cases from "./scenarios.cases.json";

test.each(cases.waiting_for_approval)(
  "a $approval scenario that is $status waits for approval: $waits, as is_waiting_for_approval says",
  ({ approval, status, waits }) => {
    expect(isWaitingForApproval(approval, status)).toBe(waits);
  },
);

test.each(cases.names)(
  "scenario $scenario_id is named $name, as name_scenario says",
  ({ scenario_id, name }) => {
    expect(nameScenario(scenario_id)).toBe(name);
  },
);

test("every exported scenario value is the protocol's, as the shared cases hold them", () => {
  const exported = Object.fromEntries(
    Object.entries(scenarios).filter(([, value]) => typeof value !== "function"),
  );

  expect(exported).toEqual(cases.values);
});
