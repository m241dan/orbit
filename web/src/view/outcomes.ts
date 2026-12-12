/**
 * Following what the control plane makes of the commands sent: what to do once each is accepted
 * or refused, by command id, or for only the latest of a kind where a newer one supersedes it,
 * as `orbit.tui.view.outcomes` does.
 */

import type { CommandAccepted } from "../protocol";

/** What a command refused because the link is down says, as the TUI says it. */
export const NOT_CONNECTED = "Not connected";

/** The refusal code of a command refused because the link is down. */
export const INVALID = "invalid";

/** The refusal code of a command refused because another turn holds its lane. */
export const BUSY = "busy";

/**
 * What to do once a command is `accepted`, told its `CommandAccepted`, and once it's `refused` or isn't sent, after which
 * `why`, if given, takes the message saying why, in place of it being shown elsewhere, and
 * `code` the refusal's code; when it `supersedes`, it's awaited in place of any earlier command
 * of its kind and `scope`, such as the paging a `History` asks for, that does too.
 */
export interface Awaited {
  readonly accepted?: (accepted: CommandAccepted) => void;
  readonly refused?: () => void;
  readonly why?: (message: string) => void;
  readonly code?: (code: string) => void;
  readonly supersedes?: boolean;
  readonly scope?: string;
}

/** A command whose outcome is awaited: its kind, and what awaits it. */
interface Awaiting {
  readonly kind: string;
  readonly awaited: Awaited;
}

/**
 * The commands whose outcome is `awaiting`, by command id, and those `superseded` by a newer one
 * of their kind, whose outcome, once it arrives, is left out.
 */
export interface Outcomes {
  readonly awaiting: ReadonlyMap<string, Awaiting>;
  readonly superseded: ReadonlySet<string>;
}

/** Nothing awaited or superseded. */
export const NO_OUTCOMES: Outcomes = { awaiting: new Map(), superseded: new Set() };

/** What settling a command superseded by a newer one of its kind gives, in place of what awaited it. */
export const SUPERSEDED = "superseded";

/** What a command's outcome settles: what awaited it, `SUPERSEDED`, or nothing. */
export type Settled = Awaited | typeof SUPERSEDED | null;

/**
 * `outcomes` also awaiting the outcome of `commandId`, a command of the `kind`, as `awaited`;
 * one that supersedes takes the place of any earlier superseding command of that kind and scope,
 * so only the latest counts, and the earlier is remembered as superseded.
 */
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

/**
 * `outcomes` no longer awaiting or remembering `commandId`, and what its outcome settles: what
 * awaited it, `SUPERSEDED` if a newer command took its place, or nothing.
 */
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
