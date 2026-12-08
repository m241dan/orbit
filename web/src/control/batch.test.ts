/** The batch view's controller over states the page can't reach: its batch gone, or past its rows. */

import type { BatchSummary, CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE, PICKER_OPENED } from "../state/app";
import { openBatchView } from "../state/batches";
import { NOWHERE } from "../state/place";
import { BATCH_ACT_KEYS, BATCH_BACK_KEY, BatchControl, findShownBatch } from "./batch";
import { CommandDesk } from "./desk";

const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: [],
  spec: { name: "bug-sweep" },
};

/** The state with the batch view of `name` open over the workspace picker, keeping `batches`. */
function viewing(name: string, batches: BatchSummary[]): AppState {
  return { ...INITIAL_STATE, batches, picker: { ...PICKER_OPENED, batch: openBatchView(name) } };
}

/** A batch view's controller over a desk, recording what's sent and dispatched. */
function controlOver() {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const control = new BatchControl({ desk, dispatch: (event) => events.push(event) });
  return { control, sent, events };
}

test("a view whose batch is gone shows nothing, binds no key and sends nothing", () => {
  const { control, sent, events } = controlOver();
  const gone = viewing("bug-sweep", []);

  control.pick(gone, 0);
  control.answer(gone, true);

  expect(findShownBatch(gone)).toBeNull();
  expect(findShownBatch(INITIAL_STATE)).toBeNull();
  expect(control.keys(gone)).toEqual([]);
  expect(sent).toEqual([]);
  expect(events).toEqual([{ kind: "batchAsked", asking: "nothing" }]);
});

test("picking past the rows, or confirming with nothing asked, sends nothing", () => {
  const { control, sent } = controlOver();
  const shown = viewing("bug-sweep", [SWEEP]);

  control.pick(shown, 0);
  control.answer(shown, true);

  expect(sent).toEqual([]);
});

test("the keys the batch view's buttons name are the ones its list binds", () => {
  const { control } = controlOver();
  const keys = control.keys(viewing("bug-sweep", [SWEEP]));

  expect(keys.map(({ key, description }) => [key, description])).toEqual(
    expect.arrayContaining([
      [BATCH_ACT_KEYS.stop, "Stop"],
      [BATCH_ACT_KEYS.stop_now, "Stop now"],
      [BATCH_ACT_KEYS.resume, "Resume"],
      [BATCH_ACT_KEYS.delete, "Delete"],
      [BATCH_BACK_KEY, "Back"],
    ]),
  );
});
