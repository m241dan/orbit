import type { AgentEntry, TriggerEntry } from "../protocol";

function trigger(name: string, roles: string[], tab: string | null = null): TriggerEntry {
  return { name, label: name, manual: false, roles, tab };
}

function manual(name: string, label: string, roles: string[], tab: string): TriggerEntry {
  return { ...trigger(name, roles, tab), label, manual: true };
}

const SUPER_LENSES = ["style-reviewer", "drift-reviewer", "scaling-reviewer"];

export const SHIPPED_TRIGGERS: readonly TriggerEntry[] = [
  ...["fit", "bugs", "tests", "logic", "security", "performance"].map((lens) =>
    trigger(`${lens}-review`, [`${lens}-reviewer`], "review"),
  ),
  trigger("merge-pass", ["reviewer"], "review"),
  trigger("super-merge-pass", ["reviewer"], "super-review"),
  manual("super-review", "Super review", SUPER_LENSES, "super-review"),
  manual("knowledge-review", "Knowledge review", ["knowledge-reviewer"], "knowledge-review"),
  manual("knowledge-sweep", "Knowledge sweep", ["knowledge-reviewer"], "knowledge-review"),
  trigger("super-fix-review", SUPER_LENSES, "review"),
  manual("overview", "Update overview", ["overview-writer"], "overview"),
];

export function role(name: string, conversational = false, lane = "work"): AgentEntry {
  return { name, label: name, conversational, lane };
}

export const WORKSPACE_ROLES: readonly AgentEntry[] = [
  role("planner", true, "planner"),
  role("architect", true, "architect"),
  role("coder"),
  role("experimenter"),
];
