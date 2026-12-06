/** Firing triggers by hand, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { SHIPPED_TRIGGERS } from "../testing/tabs";
import type { Command, Sending } from "./desk";
import { TriggerControl } from "./trigger-keys";

/** A command the controller sent, and what awaits its outcome. */
type Sent = [Command, Sending | undefined];

/** A controller recording what it dispatches and what it sends. */
function control(): { triggers: TriggerControl; events: AppEvent[]; sent: Sent[] } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const triggers = new TriggerControl({ desk, dispatch: (event) => events.push(event) });
  return { triggers, events, sent };
}

/** The app viewing s1 on w1, the Catalog listing the shipped triggers. */
const VIEWING: AppState = {
  ...INITIAL_STATE,
  triggers: SHIPPED_TRIGGERS,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

test("each key is shown by its trigger's label and fires it", () => {
  const { triggers, sent } = control();
  const keys = triggers.keys(VIEWING);

  for (const binding of keys) {
    binding.run();
  }

  expect(keys.map(({ key, description }) => `${key} ${description}`)).toEqual([
    "ctrl+g Super review",
    "ctrl+d Knowledge review",
    "ctrl+u Knowledge sweep",
    "ctrl+a Update overview",
  ]);
  expect(sent.map(([command]) => command)).toEqual(
    ["super-review", "knowledge-review", "knowledge-sweep", "overview"].map((trigger) => ({
      type: "fire_trigger",
      trigger,
    })),
  );
});

test("a refusal shows in the conversation", () => {
  const { triggers, events, sent } = control();

  triggers.fire(VIEWING, "overview");
  sent[0]?.[1]?.why?.("The overview-writer role is disabled in this project's config.");

  expect(events).toEqual([
    {
      kind: "refusalShown",
      message: "The overview-writer role is disabled in this project's config.",
    },
  ]);
});

test("nothing fires while no session is viewed", () => {
  const { triggers, sent } = control();

  triggers.fire({ ...VIEWING, place: NOWHERE }, "overview");

  expect(sent).toEqual([]);
});
