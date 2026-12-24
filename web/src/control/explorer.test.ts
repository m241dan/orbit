import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { EXPLORER_OPENED } from "../state/explorer";
import { NOWHERE } from "../state/place";
import { PICKER_OPENED } from "../testing/picker";
import { CommandDesk } from "./desk";
import { ExplorerControl } from "./explorer";

const AWAITING: AppState = {
  ...INITIAL_STATE,
  picker: { ...PICKER_OPENED, explorer: EXPLORER_OPENED },
};

function makeExplorer(state: AppState = AWAITING) {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const explorer = new ExplorerControl({
    desk,
    dispatch: (event) => events.push(event),
    read: () => state,
  });
  return { explorer, sent, events };
}

test("choosing, entering, going up and adding before a listing sends nothing", () => {
  const { explorer, sent, events } = makeExplorer(AWAITING);

  explorer.choose(null);
  explorer.choose(0);
  explorer.into();
  explorer.up();
  explorer.add();
  explorer.addAt(0);

  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});

test("the closed explorer binds no keys and sends nothing", () => {
  const { explorer, sent } = makeExplorer(INITIAL_STATE);

  expect(explorer.keys()).toEqual([]);
  explorer.up();

  expect(sent).toEqual([]);
});

test("enter with no row highlighted chooses nothing", () => {
  const { explorer, sent } = makeExplorer(AWAITING);

  explorer
    .keys()
    .find((binding) => binding.key === "enter")
    ?.run();

  expect(sent).toEqual([]);
});

test("completing in the closed explorer, or with nothing typed, sends nothing", () => {
  const closed = makeExplorer(INITIAL_STATE);
  const awaiting = makeExplorer(AWAITING);

  closed.explorer.complete();
  awaiting.explorer.complete();

  expect([...closed.sent, ...awaiting.sent]).toEqual([]);
  expect([...closed.events, ...awaiting.events]).toEqual([]);
});
