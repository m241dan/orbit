import { isWaitingForApproval } from "./scenarios";
import cases from "./scenarios.cases.json";

test.each(cases.waiting_for_approval)(
  "a $approval scenario that is $status waits for approval: $waits, as is_waiting_for_approval says",
  ({ approval, status, waits }) => {
    expect(isWaitingForApproval(approval, status)).toBe(waits);
  },
);
