/**
 * Flow's window: Live, the last 30 minutes and whatever is still open, or the whole Session; how
 * old each task's work is against it, and how recent work fades with age.
 */

import type { TaskState } from "../../protocol";
import type { FlowPlace } from "./stages";

/** How much of the session Flow shows: `live`, the last `LIVE_WINDOW` and what's open, or all of it. */
export type FlowWindow = "live" | "session";

/** How far back Live reaches: 30 minutes, in milliseconds. */
export const LIVE_WINDOW = 30 * 60_000;

/** How faint recent work is at the window's edge, as a share of full. */
export const EDGE_FADE = 0.4;

/** How many steps recent work fades through, from full down to `EDGE_FADE`: one per 2.5 minutes. */
export const FADE_STEPS = 12;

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

/**
 * How strongly `task`'s work is drawn at `now`, from 1, ending now or not ended, down linearly to
 * `EDGE_FADE` at the window's edge, and never fainter.
 */
export function fadeByAge(task: TaskState, now: number): number {
  const ended = readTime(task.ended_at);
  const age = ended === null ? 0 : Math.max(0, Math.min(now - ended, LIVE_WINDOW));
  return 1 - ((1 - EDGE_FADE) * age) / LIVE_WINDOW;
}

/**
 * How strongly `task`'s work is drawn at `now`, `fadeByAge` rounded to the nearest of
 * `FADE_STEPS` even steps down to `EDGE_FADE`, so a drawing of it changes only as it steps.
 */
export function stepFadeByAge(task: TaskState, now: number): number {
  const step = Math.round(((1 - fadeByAge(task, now)) / (1 - EDGE_FADE)) * FADE_STEPS);
  return 1 - ((1 - EDGE_FADE) * step) / FADE_STEPS;
}

/** Whether a task standing at `place` landed: at Done, not failed anywhere on the way. */
function isLanded(place: FlowPlace): boolean {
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
