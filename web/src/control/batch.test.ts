import type { BatchSummary, CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { openBatchView } from "../state/batches";
import { NOWHERE } from "../state/place";
import { findShownBatch } from "../state/shown";
import { PICKER_OPENED } from "../testing/picker";
import { BATCH_ACT_KEYS, BATCH_BACK_KEY, BatchControl } from "./batch";
import { CommandDesk } from "./desk";

const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: [],
  spec: { name: "bug-sweep" },
};

function openBatch(name: string, batches: BatchSummary[]): AppState {
  return { ...INITIAL_STATE, batches, picker: { ...PICKER_OPENED, batch: openBatchView(name) } };
}

function controlOver(state: AppState) {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const control = new BatchControl({
    desk,
    dispatch: (event) => events.push(event),
    read: () => state,
  });
  return { control, sent, events };
}

test("a view whose batch is gone shows nothing, binds no key, asks nothing and sends nothing", () => {
  const gone = openBatch("bug-sweep", []);
  const { control, sent, events } = controlOver(gone);

  control.pick(0);
  control.delete();

  expect(findShownBatch(gone)).toBeNull();
  expect(findShownBatch(INITIAL_STATE)).toBeNull();
  expect(control.keys()).toEqual([]);
  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});

test("picking past the rows sends nothing", () => {
  const { control, sent } = controlOver(openBatch("bug-sweep", [SWEEP]));

  control.pick(0);

  expect(sent).toEqual([]);
});

test("the keys the batch view's buttons name are the ones its list binds", () => {
  const { control } = controlOver(openBatch("bug-sweep", [SWEEP]));
  const keys = control.keys();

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
