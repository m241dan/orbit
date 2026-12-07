/** The dialog starting a batch over states the page can't reach: closed, or the picker closed. */

import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE, PICKER_OPENED } from "../state/app";
import { NOWHERE } from "../state/place";
import { BatchStarting } from "./batchStart";
import { CommandDesk } from "./desk";

/** A dialog's controller over a desk, recording what's sent and dispatched. */
function controlStarting() {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const starting = new BatchStarting({ desk, dispatch: (event) => events.push(event) });
  return { starting, sent, events };
}

test.each<[string, AppState]>([
  ["the picker closed", INITIAL_STATE],
  ["the dialog closed", { ...INITIAL_STATE, picker: PICKER_OPENED }],
])("with %s, starting sends nothing and no key is bound", (_, state) => {
  const { starting, sent, events } = controlStarting();

  starting.start(state);

  expect(starting.keys(state)).toEqual([]);
  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});
