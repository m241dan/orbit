import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import type { Sent } from "../testing/control";
import { SHIPPED_TRIGGERS } from "../testing/tabs";
import type { Command, Sending } from "./desk";
import { TriggerControl } from "./trigger-keys";

const VIEWING: AppState = {
  ...INITIAL_STATE,
  triggers: SHIPPED_TRIGGERS,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

function control(state: AppState = VIEWING): {
  triggers: TriggerControl;
  events: AppEvent[];
  sent: Sent[];
} {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const dispatch = (event: AppEvent) => events.push(event);
  const triggers = new TriggerControl({ desk, dispatch, read: () => state });
  return { triggers, events, sent };
}

test("each key is shown by its trigger's label and fires it", () => {
  const { triggers, sent } = control();
  const keys = triggers.keys();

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

test("a fired trigger leaves its refusal to the desk", () => {
  const { triggers, sent } = control();

  triggers.fire("overview");

  expect(sent).toEqual([[{ type: "fire_trigger", trigger: "overview" }, undefined]]);
});

test("nothing fires while no session is viewed", () => {
  const { triggers, sent } = control({ ...VIEWING, place: NOWHERE });

  triggers.fire("overview");

  expect(sent).toEqual([]);
});
