import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { PICKER_OPENED } from "../testing/picker";
import { BatchStarting } from "./batchStart";
import { CommandDesk } from "./desk";

function controlStarting(state: AppState) {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const starting = new BatchStarting({
    desk,
    dispatch: (event) => events.push(event),
    read: () => state,
  });
  return { starting, sent, events };
}

test.each<[string, AppState]>([
  ["the picker closed", INITIAL_STATE],
  ["the dialog closed", { ...INITIAL_STATE, picker: PICKER_OPENED }],
])("with %s, starting sends nothing and no key is bound", (_, state) => {
  const { starting, sent, events } = controlStarting(state);

  starting.start();

  expect(starting.keys()).toEqual([]);
  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});
