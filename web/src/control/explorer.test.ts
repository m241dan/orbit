/** The explorer's controller: what it sends and tells the app, on the paths the app can't reach. */

import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE, PICKER_OPENED } from "../state/app";
import { EXPLORER_OPENED } from "../state/explorer";
import { NOWHERE } from "../state/place";
import { CommandDesk } from "./desk";
import { ExplorerControl } from "./explorer";

/** An explorer over a desk over a fake link, recording what's sent and dispatched. */
function makeExplorer() {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const explorer = new ExplorerControl({ desk, dispatch: (event) => events.push(event) });
  return { explorer, sent, events };
}

const AWAITING: AppState = {
  ...INITIAL_STATE,
  picker: { ...PICKER_OPENED, explorer: EXPLORER_OPENED },
};

test("choosing, entering, going up and adding before a listing sends nothing", () => {
  const { explorer, sent, events } = makeExplorer();

  explorer.choose(AWAITING, null);
  explorer.choose(AWAITING, 0);
  explorer.into(AWAITING);
  explorer.up(AWAITING);
  explorer.add(AWAITING);
  explorer.addAt(AWAITING, 0);

  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});

test("the closed explorer binds no keys and sends nothing", () => {
  const { explorer, sent } = makeExplorer();

  expect(explorer.keys(INITIAL_STATE)).toEqual([]);
  explorer.up(INITIAL_STATE);

  expect(sent).toEqual([]);
});

test("enter with no row highlighted chooses nothing", () => {
  const { explorer, sent } = makeExplorer();

  explorer
    .keys(AWAITING)
    .find((binding) => binding.key === "enter")
    ?.run();

  expect(sent).toEqual([]);
});

test("completing in the closed explorer, or with nothing typed, sends nothing", () => {
  const { explorer, sent, events } = makeExplorer();

  explorer.complete(INITIAL_STATE);
  explorer.complete(AWAITING);

  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});
