/** The storage halt's controller, apart from the app. */

import type { AppEvent } from "../state/app";
import type { Command, Sending } from "./desk";
import { HaltControl } from "./halt-keys";

/** A controller recording what it sends, dispatches and asks its scroller to scroll by. */
function control() {
  const sent: [Command, Sending][] = [];
  const events: AppEvent[] = [];
  const desk = {
    send: (command: Command, sending: Sending = {}) => {
      sent.push([command, sending]);
      return true;
    },
  };
  const halt = new HaltControl({ desk, dispatch: (event) => events.push(event) });
  const scrolled: number[] = [];
  halt.attach({ scrollBy: (lines) => scrolled.push(lines) });
  return { halt, sent, events, scrolled };
}

/** Run the binding of `key` among `halt`'s keys. */
function press(halt: HaltControl, key: string): void {
  const binding = halt.keys().find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("enter sends ResumeStorage, superseding any earlier try, lifting the halt once accepted", () => {
  const { halt, sent, events } = control();
  press(halt, "enter");

  const [[command, sending] = []] = sent;
  expect(command).toEqual({ type: "resume_storage" });
  expect(sending?.supersedes).toBe(true);
  sending?.accepted?.({ type: "command_accepted", command_id: "c1" });
  expect(events).toEqual([{ kind: "haltLifted" }]);
});

test("a refused try says nothing where the refusals show", () => {
  const { halt, sent, events } = control();
  halt.retry();

  const [[, sending] = []] = sent;
  expect(sending?.why).toBeDefined();
  sending?.why?.("Still full.");
  expect(events).toEqual([]);
});

test("j, k and the arrows scroll it, and esc closes it", () => {
  const { halt, events, scrolled } = control();
  for (const key of ["j", "down", "k", "up", "esc"]) {
    press(halt, key);
  }

  expect(halt.keys().map(({ key }) => key)).toEqual(["enter", "j", "down", "k", "up", "esc"]);
  expect(scrolled).toEqual([1, 1, -1, -1]);
  expect(events).toEqual([{ kind: "haltClosed" }]);
});
