/** The halt's wording: its title, its hint, and what its banner says of the write that failed. */

import { HALT_HINT, HALT_TITLE, haltStatus } from "./storage";

const EVENT_LOG =
  "Orbit stopped this session: saving the event log to /s/orbit.db failed.\n" +
  "The error (disk full): database or disk is full";

test.each([
  ["the failed event log", EVENT_LOG, "event log"],
  [
    "the failed session record",
    "Saving the session record failed, so orbit is stopping the session.",
    "session record",
  ],
  [
    "the failed review count",
    "Orbit stopped this session: saving the review count to /s/orbit.db failed.",
    "review count",
  ],
  [
    "storage, reading only the first line",
    "Something went wrong.\nThe event log is fine.",
    "storage",
  ],
])("the status names %s", (_, explanation, failed) => {
  expect(haltStatus(explanation)).toBe(`Session stopped: ${failed} failed; see the transcript`);
});

test("the modal is titled and names its keys", () => {
  expect(HALT_TITLE).toBe("Session stopped: storage failed");
  expect(HALT_HINT).toBe("enter try again · esc close");
});
