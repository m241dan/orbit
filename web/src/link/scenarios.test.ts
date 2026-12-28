import * as scenarios from "./scenarios";
import { isWaitingForApproval } from "./scenarios";
import cases from "./scenarios.cases.json";

test.each(cases.waiting_for_approval)(
  "a $approval scenario that is $status waits for approval: $waits, as is_waiting_for_approval says",
  ({ approval, status, waits }) => {
    expect(isWaitingForApproval(approval, status)).toBe(waits);
  },
);

test("every exported scenario value is the protocol's, as the shared cases hold them", () => {
  const exported = Object.fromEntries(
    Object.entries(scenarios).filter(([, value]) => typeof value === "string"),
  );

  expect(exported).toEqual(cases.values);
});
