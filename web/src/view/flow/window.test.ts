/** Flow's window: each task's age against it, how recent work fades, and the history it leaves. */

import type { TaskState } from "../../protocol";
import type { FlowPlace } from "./stages";
import {
  EDGE_FADE,
  FADE_STEP,
  fadeByAge,
  findAxisEnd,
  findTaskAge,
  LIVE_WINDOW,
  listHistory,
  METRO_AXIS_STEP,
  readTime,
  type TaskAge,
} from "./window";

const NOW = Date.parse("2026-12-10T12:00:00Z");

const MINUTE = 60_000;

const DONE: FlowPlace = { station: "done", reach: "passed" };

/** A completed task `id` ended `ago` milliseconds before `NOW`, or not ended for none. */
function ended(ago: number | null, id = "7"): TaskState {
  return {
    id,
    status: "completed",
    task: { prompt: "token bucket" },
    ended_at: ago === null ? null : new Date(NOW - ago).toISOString(),
  };
}

test.each<[string, number | null, FlowPlace, TaskAge]>([
  ["no end is in flight", null, { station: "code", reach: "here" }, "in flight"],
  ["ended 10 minutes ago is recent", 10 * MINUTE, DONE, "recent"],
  ["ended 40 minutes ago is history", 40 * MINUTE, DONE, "history"],
  [
    "failed 40 minutes ago is history",
    40 * MINUTE,
    { station: "checks", reach: "failed" },
    "history",
  ],
  [
    "held at Land 40 minutes on is in flight",
    40 * MINUTE,
    { station: "land", reach: "held" },
    "in flight",
  ],
  [
    "at Lenses 40 minutes on is in flight",
    40 * MINUTE,
    { station: "lenses", reach: "here" },
    "in flight",
  ],
  [
    "at Merge pass 40 minutes on is in flight",
    40 * MINUTE,
    { station: "merge", reach: "here" },
    "in flight",
  ],
  ["ended at the window's edge is recent", LIVE_WINDOW, DONE, "recent"],
])("a task %s", (_, ago, place, age) => {
  expect(findTaskAge(ended(ago), place, NOW)).toBe(age);
});

test.each<[string, number | null, number]>([
  ["ending now is drawn in full", 0, 1],
  ["not ended is drawn in full", null, 1],
  ["ending later than now is drawn in full", -5 * MINUTE, 1],
  ["half the window ago is drawn at 70%", 15 * MINUTE, 0.7],
  ["at the window's edge is drawn at the edge's fade", 30 * MINUTE, EDGE_FADE],
  ["past the window is drawn no fainter than the edge", 90 * MINUTE, EDGE_FADE],
])("work %s", (_, ago, fade) => {
  expect(fadeByAge(ended(ago), NOW)).toBeCloseTo(fade);
});

test.each<[string, number, number]>([
  ["at a step's start ends at the next step", NOW, NOW + METRO_AXIS_STEP],
  ["a moment into a step ends at its end", NOW + 1, NOW + METRO_AXIS_STEP],
  ["a moment before a step's end ends there", NOW + METRO_AXIS_STEP - 1, NOW + METRO_AXIS_STEP],
  ["at the next step's start ends a step later", NOW + METRO_AXIS_STEP, NOW + 2 * METRO_AXIS_STEP],
  ["at the epoch ends one step after it", 0, METRO_AXIS_STEP],
])("Metro's 3D axis laid out at a time %s", (_, now, end) => {
  expect(findAxisEnd(now)).toBe(end);
});

test("Metro's 3D axis steps a whole number of times per fade step", () => {
  expect(FADE_STEP % METRO_AXIS_STEP).toBe(0);
});

test("the edge's fade is about 40%", () => {
  expect(EDGE_FADE).toBeCloseTo(0.4);
});

test("history lists the tasks that ended before the window, in order", () => {
  const tasks = [
    { task: ended(40 * MINUTE, "1"), place: DONE },
    { task: ended(10 * MINUTE, "2"), place: DONE },
    { task: ended(null, "3"), place: DONE },
    { task: ended(50 * MINUTE, "4"), place: DONE },
  ];

  expect(listHistory(tasks, NOW).map(({ task }) => task.id)).toEqual(["1", "4"]);
});

test.each<[string, FlowPlace]>([
  ["failed its checks", { station: "checks", reach: "failed" }],
  ["failed at Lenses", { station: "lenses", reach: "failed" }],
  ["failed its merge pass", { station: "merge", reach: "failed" }],
])("history leaves out a task that %s before the window", (_, place) => {
  const tasks = [
    { task: ended(40 * MINUTE, "1"), place },
    { task: ended(40 * MINUTE, "2"), place: DONE },
  ];

  expect(listHistory(tasks, NOW).map(({ task }) => task.id)).toEqual(["2"]);
});

test("a time reads as milliseconds since the epoch, and no time as none", () => {
  expect(readTime("2026-12-10T12:00:00Z")).toBe(NOW);
  expect(readTime(null)).toBeNull();
  expect(readTime(undefined)).toBeNull();
  expect(readTime("")).toBeNull();
});
