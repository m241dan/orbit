import type { Usage } from "../protocol";
import { addUsage, costText, NO_COST } from "./usage";
import { countNoun } from "./wording";

export const NAMED_CONSULTANTS = 2;

export const SPENDING_TITLE = "Usage by role";
export const SPENDING_HINT = "j/k scroll · esc close";
export const NO_SPENDING = "Nothing spent yet.";
export const CLOSE_SPENDING_LABEL = "Close";
export const OPEN_SPENDING_LABEL = "Usage by role";

export type RoleSpent = Readonly<Record<string, Usage>>;

export type CausedSpent = Readonly<Record<string, Readonly<Record<string, Usage>>>>;

function wordCost(usage: Usage): string {
  return costText(usage) || NO_COST;
}

function sumUsage(usages: readonly Usage[]): Usage {
  return usages.reduce<Usage>(addUsage, {});
}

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

function describeVia(caused: Readonly<Record<string, Usage>>): string {
  const entries = Object.entries(caused);
  if (entries.length > NAMED_CONSULTANTS) {
    const sum = sumUsage(Object.values(caused));
    return `via ${countNoun(entries.length, "consultant")} ${wordCost(sum)}`;
  }
  return `via ${entries.map(([name, usage]) => `${name} ${wordCost(usage)}`).join(", ")}`;
}

export function describeSpending(roleSpent: RoleSpent, causedSpent: CausedSpent): string {
  const roles = [...new Set([...Object.keys(roleSpent), ...Object.keys(causedSpent)])];
  const lines = roles.flatMap((role) => listRoleLines(role, roleSpent, causedSpent));
  return lines.join("\n") || NO_SPENDING;
}

function listRoleLines(role: string, roleSpent: RoleSpent, causedSpent: CausedSpent): string[] {
  const caused = Object.entries(causedSpent[role] ?? {});
  const own = `${role}: ${wordCost(roleSpent[role] ?? {})} itself`;
  return [own, ...caused.map(([name, usage]) => `  caused ${name}: ${wordCost(usage)}`)];
}
