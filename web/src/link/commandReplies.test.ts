import cases from "./command_replies.cases.json";
import { readExitStatus } from "./commandReplies";

test.each(cases.exit_statuses)(
  "a run_command reply opening $opening reads as exit status $status",
  ({ status, opening }) => {
    expect(readExitStatus(opening)).toBe(status);
  },
);

test.each(["boom\nExit status 3.", "Exit code 4", "The command couldn't start: no image"])(
  "a reply %j that doesn't open with an exit status reads as none",
  (reply) => {
    expect(readExitStatus(reply)).toBeNull();
  },
);
