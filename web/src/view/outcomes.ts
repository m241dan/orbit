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

/**
 * What to do once a command is `accepted`, told its `CommandAccepted`, and once it's `refused` or isn't sent, after which
 * `why`, if given, takes the message saying why, in place of it being shown elsewhere, and
 * `code` the refusal's code; when it `supersedes`, it's awaited in place of any earlier command
 * of its kind that does too.
 */
export interface Awaited {
  readonly accepted?: (accepted: CommandAccepted) => void;
  readonly refused?: () => void;
  readonly why?: (message: string) => void;
  readonly code?: (code: string) => void;
  readonly supersedes?: boolean;
}

/** A command whose outcome is awaited: its kind, and what awaits it. */
interface Awaiting {
  readonly kind: string;
  readonly awaited: Awaited;
}

/** The commands whose outcome is awaited, by command id. */
export type Outcomes = ReadonlyMap<string, Awaiting>;

/** Nothing awaited. */
export const NO_OUTCOMES: Outcomes = new Map();

/**
 * `outcomes` also awaiting the outcome of `commandId`, a command of the `kind`, as `awaited`;
 * one that supersedes takes the place of any earlier superseding command of that kind, so only
 * the latest counts.
 */
export function awaiting(
  outcomes: Outcomes,
  commandId: string,
  kind: string,
  awaited: Awaited,
): Outcomes {
  const superseded = (entry: Awaiting) =>
    awaited.supersedes === true && entry.awaited.supersedes === true && entry.kind === kind;
  const kept = [...outcomes].filter(([, entry]) => !superseded(entry));
  return new Map([...kept, [commandId, { kind, awaited }]]);
}

/** `outcomes` no longer awaiting `commandId`'s outcome, and what awaited it, if anything did. */
export function settleOutcome(outcomes: Outcomes, commandId: string): [Outcomes, Awaited | null] {
  const entry = outcomes.get(commandId);
  if (entry === undefined) {
    return [outcomes, null];
  }
  const rest = new Map([...outcomes].filter(([key]) => key !== commandId));
  return [rest, entry.awaited];
}
