/**
 * Flow's window: Live, the last 30 minutes and whatever is still open, or the whole Session; how
 * old each task's work is against it, and how recent work fades with age.
 */

import type { TaskState } from "../../protocol";
import { listTitles } from "../tasks";
import type { FlowPlace } from "./stages";
import { wordLandedEarlier } from "./words";

/** How much of the session Flow shows: `live`, the last `LIVE_WINDOW` and what's open, or all of it. */
export type FlowWindow = "live" | "session";

/** How far back Live reaches: 30 minutes, in milliseconds. */
export const LIVE_WINDOW = 30 * 60_000;

/** How faint recent work is at the window's edge, as a share of full. */
export const EDGE_FADE = 0.4;

/** How many fades recent work steps through, from full down to `EDGE_FADE`: one per 2.5 minutes. */
export const FADE_STEPS = 12;

/** How long recent work holds each fade step: `LIVE_WINDOW` over `FADE_STEPS`, 2.5 minutes. */
export const FADE_STEP = LIVE_WINDOW / FADE_STEPS;

/**
 * How old a task's work is: `in flight` while it's open, `recent` once it ended inside the window,
 * `history` once it ended before it.
 */
export type TaskAge = "in flight" | "recent" | "history";

/** A task and where it stands on Flow's stages. */
export interface AgedTask {
  readonly task: TaskState;
  readonly place: FlowPlace;
}

/** The milliseconds since the epoch `time` names; none when there's no time. */
export function readTime(time: string | null | undefined): number | null {
  return time ? Date.parse(time) : null;
}

/** Whether a task standing at `place` is still open: here at a stage, or held there. */
function isOpen(place: FlowPlace): boolean {
  return place.reach === "here" || place.reach === "held";
}

/**
 * How old `task`'s work is at `now`, standing at `place`: in flight with no end or while its stage
 * is open, as when it's held at Land or waits at Lenses or Merge pass; else recent when it ended
 * within `LIVE_WINDOW` of `now`, history before that.
 */
export function findTaskAge(task: TaskState, place: FlowPlace, now: number): TaskAge {
  const ended = readTime(task.ended_at);
  if (ended === null || isOpen(place)) {
    return "in flight";
  }
  return now - ended > LIVE_WINDOW ? "history" : "recent";
}

/** How long ago `task` ended at `now`, from 0, ending now or not ended, up to `LIVE_WINDOW`. */
function measureAge(task: TaskState, now: number): number {
  const ended = readTime(task.ended_at);
  return ended === null ? 0 : Math.max(0, Math.min(now - ended, LIVE_WINDOW));
}

/**
 * How strongly `task`'s work is drawn at `now`, from 1, ending now or not ended, down linearly to
 * `EDGE_FADE` at the window's edge, and never fainter.
 */
export function fadeByAge(task: TaskState, now: number): number {
  return 1 - ((1 - EDGE_FADE) * measureAge(task, now)) / LIVE_WINDOW;
}

/** The instant `now` falls in the fade step of: `now` snapped down to a multiple of `FADE_STEP`. */
export function findFadeStepStart(now: number): number {
  return Math.floor(now / FADE_STEP) * FADE_STEP;
}

/**
 * How often Metro's 3D time axis moves on, 30 seconds: Live's window over 60, so a step slides the
 * tunnel by a 60th of its length, about half a scene unit, small enough to read as following now,
 * while a quiet map rebuilds its 30 lines' tubes at most twice a minute rather than on every
 * 5-second tick. It divides `FADE_STEP`, so a line stepping fainter never rebuilds them between
 * the axis's own steps.
 */
export const METRO_AXIS_STEP = 30_000;

/**
 * The instant Metro's 3D time axis ends at, laid out at `now`: the end of the `METRO_AXIS_STEP`
 * `now` falls in, so every time up to `now` fits on it, and, within a step, a task changing leaves
 * the axis, and every other line laid out on it, as it was.
 */
export function findAxisEnd(now: number): number {
  return (Math.floor(now / METRO_AXIS_STEP) + 1) * METRO_AXIS_STEP;
}

/**
 * How strongly `task`'s work is drawn at `now`, one of `FADE_STEPS` even fades from 1 down to
 * `EDGE_FADE`: a step fainter for each whole `FADE_STEP` it had ended by `now` snapped down to its
 * step (`findFadeStepStart`), full if it ended after that or within the step, and `EDGE_FADE`
 * through the window's last `FADE_STEP`, so work about to leave the window is as faint as
 * Orbital's. Every task reads the same snapped clock, so all of them step together, at most once
 * per `FADE_STEP` however many there are, tasks ending within one step keep the same fade, and a
 * drawing of them changes only as that clock steps.
 */
export function stepFadeByAge(task: TaskState, now: number): number {
  const last = FADE_STEPS - 1;
  const step = Math.min(Math.floor(measureAge(task, findFadeStepStart(now)) / FADE_STEP), last);
  return 1 - ((1 - EDGE_FADE) * step) / last;
}

/**
 * Whether a task standing at `place` landed: at Done, not failed anywhere on the way, as a task
 * only ever stands at Done having passed every stage.
 */
export function isLanded(place: FlowPlace): boolean {
  return place.station === "done";
}

/**
 * The tasks of `tasks` that landed and whose work is history at `now`, in order; a failed task
 * never joins them, however long ago it ended, so it keeps its own place.
 */
export function listHistory<T extends AgedTask>(tasks: readonly T[], now: number): T[] {
  return tasks.filter(
    ({ task, place }) => isLanded(place) && findTaskAge(task, place, now) === "history",
  );
}

/** A task as the Landed card lists it: its `id` and its `title`. */
export interface FlowTaskRef {
  readonly id: string;
  readonly title: string;
}

/**
 * A view's history in Live, the landed tasks folded away because their work is history: its
 * `label`, `3 landed earlier`, and its `tasks`, in task order, as the Landed card lists them.
 */
export interface FlowHistory {
  readonly label: string;
  readonly tasks: readonly FlowTaskRef[];
}

/** The tasks of a window split: those folded into its `history`, and the `rest`, each in order. */
export interface LiveSplit<T> {
  readonly history: T[];
  readonly rest: T[];
}

/**
 * The tasks of `tasks` split in `window` at `now`: in Live, those `listHistory` lists fold into
 * `history`, failed tasks staying in `rest` however long ago they ended; in Session, none fold.
 */
export function splitLive<T extends AgedTask>(
  tasks: readonly T[],
  window: FlowWindow,
  now: number,
): LiveSplit<T> {
  const history = window === "live" ? listHistory(tasks, now) : [];
  // A set, so telling history from the rest stays linear however many tasks there are.
  const folded = new Set(history);
  return { history, rest: tasks.filter((each) => !folded.has(each)) };
}

/** The history of the landed tasks of `history`, a window split's; none for none. */
export function buildHistory(history: readonly AgedTask[]): FlowHistory | null {
  if (history.length === 0) {
    return null;
  }
  return {
    label: wordLandedEarlier(history.length),
    tasks: listTitles(history.map(({ task }) => task)),
  };
}

/**
 * How strongly `task`'s work, standing at `place`, is drawn in `window` at `now`: as `fade` has
 * it if it's Live's recent work, else in full.
 */
export function fadeInWindow(
  task: TaskState,
  place: FlowPlace,
  window: FlowWindow,
  now: number,
  fade: (task: TaskState, now: number) => number,
): number {
  return window === "live" && findTaskAge(task, place, now) === "recent" ? fade(task, now) : 1;
}
