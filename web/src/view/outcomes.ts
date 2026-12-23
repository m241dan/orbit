import type { CommandAccepted } from "../protocol";

export const NOT_CONNECTED = "Not connected";

export const INVALID = "invalid";

export const BUSY = "busy";

/**
 * Given `why`, a refusal's message goes to it in place of being shown elsewhere. A command that
 * `supersedes` replaces any earlier superseding one of its kind and `scope`.
 */
export interface Awaited {
  readonly accepted?: (accepted: CommandAccepted) => void;
  readonly refused?: () => void;
  readonly why?: (message: string) => void;
  readonly code?: (code: string) => void;
  readonly supersedes?: boolean;
  readonly scope?: string;
}

interface Awaiting {
  readonly kind: string;
  readonly awaited: Awaited;
}

export interface Outcomes {
  readonly awaiting: ReadonlyMap<string, Awaiting>;
  readonly superseded: ReadonlySet<string>;
}

export const NO_OUTCOMES: Outcomes = { awaiting: new Map(), superseded: new Set() };

export const SUPERSEDED = "superseded";

export type Settled = Awaited | typeof SUPERSEDED | null;

export function awaiting(
  outcomes: Outcomes,
  commandId: string,
  kind: string,
  awaited: Awaited,
): Outcomes {
  const isSuperseded = (entry: Awaiting) =>
    awaited.supersedes === true &&
    entry.awaited.supersedes === true &&
    entry.kind === kind &&
    entry.awaited.scope === awaited.scope;
  const entries = [...outcomes.awaiting];
  const kept = entries.filter(([, entry]) => !isSuperseded(entry));
  const dropped = entries.filter(([, entry]) => isSuperseded(entry)).map(([key]) => key);
  return {
    awaiting: new Map([...kept, [commandId, { kind, awaited }]]),
    superseded: new Set([...outcomes.superseded, ...dropped]),
  };
}

export function settleOutcome(outcomes: Outcomes, commandId: string): [Outcomes, Settled] {
  if (outcomes.superseded.has(commandId)) {
    const superseded = new Set([...outcomes.superseded].filter((key) => key !== commandId));
    return [{ ...outcomes, superseded }, SUPERSEDED];
  }
  const entry = outcomes.awaiting.get(commandId);
  if (entry === undefined) {
    return [outcomes, null];
  }
  const rest = new Map([...outcomes.awaiting].filter(([key]) => key !== commandId));
  return [{ ...outcomes, awaiting: rest }, entry.awaited];
}
