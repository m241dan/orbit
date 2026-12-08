/**
 * What the session spent, by window, ported from `orbit.tui.view.spend`: the conversation's
 * corner, the session's total, and the breakdown by role.
 */

import type { Usage } from "../protocol";
import { addUsage, costText, NO_COST } from "./usage";
import { countNoun } from "./workspaces";

/** The most consultants a role's corner names; beyond, it counts them. */
export const NAMED_CONSULTANTS = 2;

export const SPENDING_TITLE = "Usage by role";
export const SPENDING_HINT = "j/k scroll · esc close";
export const NO_SPENDING = "Nothing spent yet.";
/** The label of the breakdown's close button. */
export const CLOSE_SPENDING_LABEL = "Close";
/** The label of the usage panel's head's button opening the breakdown, shown where `u` opens it. */
export const OPEN_SPENDING_LABEL = "Usage by role";

/** What each role spent itself, by role. */
export type RoleSpent = Readonly<Record<string, Usage>>;

/** What each role caused each consultant to spend, by asker then consultant. */
export type CausedSpent = Readonly<Record<string, Readonly<Record<string, Usage>>>>;

/** What `usage` cost, `$0.00` for nothing. */
function wordCost(usage: Usage): string {
  return costText(usage) || NO_COST;
}

/** What `usages` add up to. */
function sumUsage(usages: readonly Usage[]): Usage {
  return usages.reduce<Usage>(addUsage, {});
}

/**
 * The corner of `role`'s tab: what it spent itself (`roleSpent`), then what it caused each
 * consultant to spend (`causedSpent`), named while there are at most `NAMED_CONSULTANTS`, and
 * the sum: `planner $0.42 · via experimenter $1.10 · $1.52`; just its own figure when it caused
 * nothing, and empty when it spent nothing.
 */
export function describeRoleCorner(
  role: string,
  roleSpent: RoleSpent,
  causedSpent: CausedSpent,
): string {
  const own = roleSpent[role] ?? {};
  const caused = causedSpent[role] ?? {};
  const consulted = Object.values(caused);
  if (consulted.length === 0) {
    return costText(own);
  }
  const sum = sumUsage([own, ...consulted]);
  return `${role} ${wordCost(own)} · ${describeVia(caused)} · ${wordCost(sum)}`;
}

/** What a role caused its consultants, `caused`, to spend: each named, or counted beyond two. */
function describeVia(caused: Readonly<Record<string, Usage>>): string {
  const entries = Object.entries(caused);
  if (entries.length > NAMED_CONSULTANTS) {
    const sum = sumUsage(Object.values(caused));
    return `via ${countNoun(entries.length, "consultant")} ${wordCost(sum)}`;
  }
  return `via ${entries.map(([name, usage]) => `${name} ${wordCost(usage)}`).join(", ")}`;
}

/** The All tab's corner: the session's total, `usage`; empty when it spent nothing. */
export function describeSessionCorner(usage: Usage): string {
  const cost = costText(usage);
  return cost ? `session ${cost}` : "";
}

/**
 * The breakdown by role: for each role with usage, what it spent itself and, a line each, what
 * it caused each consultant to spend; `Nothing spent yet.` while none has.
 */
export function describeSpending(roleSpent: RoleSpent, causedSpent: CausedSpent): string {
  const roles = [...new Set([...Object.keys(roleSpent), ...Object.keys(causedSpent)])];
  const lines = roles.flatMap((role) => listRoleLines(role, roleSpent, causedSpent));
  return lines.join("\n") || NO_SPENDING;
}

/** The breakdown's lines of `role`: its own spend, then what it caused each consultant to spend. */
function listRoleLines(role: string, roleSpent: RoleSpent, causedSpent: CausedSpent): string[] {
  const caused = Object.entries(causedSpent[role] ?? {});
  const own = `${role}: ${wordCost(roleSpent[role] ?? {})} itself`;
  return [own, ...caused.map(([name, usage]) => `  caused ${name}: ${wordCost(usage)}`)];
}
