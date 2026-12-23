import { LANDED_SPOKE } from "./orbital";
import type { Point3 } from "./space3d";
import type { FlowHistory } from "./window";

export interface Summary3d {
  readonly id: string;
  readonly count: number;
  readonly text: string;
  readonly at: Point3;
  readonly label: Point3;
}

export function laySummary(
  history: FlowHistory | null,
  at: Point3,
  label: Point3,
): Summary3d | null {
  if (history === null) {
    return null;
  }
  return { id: LANDED_SPOKE, count: history.tasks.length, text: history.label, at, label };
}
