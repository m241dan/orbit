import type { TaskState } from "../../protocol";
import { listTitles, type TitledTask } from "../tasks";
import type { FlowPlace } from "./stages";
import { wordLandedEarlier } from "./words";

export type FlowWindow = "live" | "session";

/** 30 minutes, in milliseconds. */
export const LIVE_WINDOW = 30 * 60_000;

export const EDGE_FADE = 0.4;

export const FADE_STEPS = 12;

export const FADE_STEP = LIVE_WINDOW / FADE_STEPS;

export type TaskAge = "in flight" | "recent" | "history";

export interface AgedTask {
  readonly task: TaskState;
  readonly place: FlowPlace;
}

export function readTime(time: string | null | undefined): number | null {
  return time ? Date.parse(time) : null;
}

function isOpen(place: FlowPlace): boolean {
  return place.reach === "here" || place.reach === "held";
}

export function findTaskAge(task: TaskState, place: FlowPlace, now: number): TaskAge {
  const ended = readTime(task.ended_at);
  if (ended === null || isOpen(place)) {
    return "in flight";
  }
  return now - ended > LIVE_WINDOW ? "history" : "recent";
}

function measureAge(task: TaskState, now: number): number {
  const ended = readTime(task.ended_at);
  return ended === null ? 0 : Math.max(0, Math.min(now - ended, LIVE_WINDOW));
}

export function fadeByAge(task: TaskState, now: number): number {
  return 1 - ((1 - EDGE_FADE) * measureAge(task, now)) / LIVE_WINDOW;
}

export function findFadeStepStart(now: number): number {
  return Math.floor(now / FADE_STEP) * FADE_STEP;
}

/**
 * A step slides the tunnel by a 60th of its length, while a quiet map rebuilds its tubes at most
 * twice a minute. It divides `FADE_STEP`, so a line stepping fainter never rebuilds them between
 * the axis's own steps.
 */
export const METRO_AXIS_STEP = 30_000;

/**
 * Within a step, a task changing leaves the axis, and every other line laid out on it, as it was.
 */
export function findAxisEnd(now: number): number {
  return (Math.floor(now / METRO_AXIS_STEP) + 1) * METRO_AXIS_STEP;
}

/**
 * Every task reads the same snapped clock, so all of them step together, at most once per
 * `FADE_STEP`.
 */
export function stepFadeByAge(task: TaskState, now: number): number {
  const last = FADE_STEPS - 1;
  const step = Math.min(Math.floor(measureAge(task, findFadeStepStart(now)) / FADE_STEP), last);
  return 1 - ((1 - EDGE_FADE) * step) / last;
}

/** A task only ever stands at Done having passed every stage. */
export function isLanded(place: FlowPlace): boolean {
  return place.station === "done";
}

export function listHistory<T extends AgedTask>(tasks: readonly T[], now: number): T[] {
  return tasks.filter(
    ({ task, place }) => isLanded(place) && findTaskAge(task, place, now) === "history",
  );
}

export interface FlowHistory {
  readonly label: string;
  readonly tasks: readonly TitledTask[];
}

export interface LiveSplit<T> {
  readonly history: T[];
  readonly rest: T[];
}

export function splitLive<T extends AgedTask>(
  tasks: readonly T[],
  window: FlowWindow,
  now: number,
): LiveSplit<T> {
  const history = window === "live" ? listHistory(tasks, now) : [];
  const folded = new Set(history);
  return { history, rest: tasks.filter((each) => !folded.has(each)) };
}

export function buildHistory(history: readonly AgedTask[]): FlowHistory | null {
  if (history.length === 0) {
    return null;
  }
  return {
    label: wordLandedEarlier(history.length),
    tasks: listTitles(history.map(({ task }) => task)),
  };
}

export function fadeInWindow(
  task: TaskState,
  place: FlowPlace,
  window: FlowWindow,
  now: number,
  fade: (task: TaskState, now: number) => number,
): number {
  return window === "live" && findTaskAge(task, place, now) === "recent" ? fade(task, now) : 1;
}
