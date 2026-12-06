/** The shipped triggers and roles, as a Catalog lists them, for tests of the conversation's tabs. */

import type { AgentEntry, TriggerEntry } from "../protocol";

/** A trigger named `name` queueing `roles`, its agents sharing the tab `tab`, if any. */
function trigger(name: string, roles: string[], tab: string | null = null): TriggerEntry {
  return { name, label: name, manual: false, roles, tab };
}

/** The built-in trigger `name`, labelled `label`, which the user fires by hand, as `trigger` says. */
function manual(name: string, label: string, roles: string[], tab: string): TriggerEntry {
  return { ...trigger(name, roles, tab), label, manual: true };
}

const SUPER_LENSES = ["style-reviewer", "drift-reviewer", "scaling-reviewer"];

/** The shipped triggers, in their order, the four the user fires by hand labelled as the Catalog labels them. */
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
  trigger("startup-check", []),
  trigger("startup-fix", ["coder"]),
  manual("overview", "Update overview", ["overview-writer"], "overview"),
];

/** A role `name` of a workspace, answering in `lane` if it's `conversational`. */
export function role(name: string, conversational = false, lane = "work"): AgentEntry {
  return { name, label: name, conversational, lane };
}

/** A workspace's roles: the planner and the architect conversational, then the coder. */
export const WORKSPACE_ROLES: readonly AgentEntry[] = [
  role("planner", true, "planner"),
  role("architect", true, "architect"),
  role("coder"),
  role("experimenter"),
];
