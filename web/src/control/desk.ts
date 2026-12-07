/**
 * Sending commands to the control plane and following what it makes of each, as
 * `orbit.tui.view.commands.CommandDesk` does.
 */

import { NotConnected } from "../link/session";
import type { CommandAccepted, CommandEnvelope, CommandRefused } from "../protocol";
import {
  type Awaited,
  awaiting,
  INVALID,
  NO_OUTCOMES,
  NOT_CONNECTED,
  type Outcomes,
  SUPERSEDED,
  settleOutcome,
} from "../view/outcomes";

/** A command the desk sends. */
export type Command = CommandEnvelope["payload"];

/** The workspace and session the app is on, which a session command's envelope names. */
export interface Spot {
  readonly workspace: string | null;
  readonly session: string | null;
}

/** How a command is sent: what awaits its outcome, and where it goes if not where the app is. */
export interface Sending extends Awaited {
  /** Where the command goes, in place of where the app is as it stands now. */
  readonly spot?: Spot;
}

/** What the desk reaches outside through. */
export interface DeskDeps {
  /** Sends an envelope through the link; throws `NotConnected` while it's down. */
  readonly send: (envelope: CommandEnvelope) => void;
  /** A fresh command id. */
  readonly newId: () => string;
  /** Where the app is, as it stands now. */
  readonly spot: () => Spot;
  /** Shows a refusal nothing awaiting it took. */
  readonly show: (refused: CommandRefused) => void;
}

/** The commands for the control plane itself, whose envelopes name no workspace or session. */
const CONTROL_PLANE_COMMANDS: ReadonlySet<Command["type"]> = new Set([
  "hello",
  "watch",
  "add_workspace",
  "remove_workspace",
  "list_directory",
  "start_batch",
  "stop_batch",
  "resume_batch",
  "delete_batch",
]);

/**
 * The envelope `command` goes in, under `commandId`: naming no workspace or session for a
 * control-plane command, those an `Attach` names for one, else those of `spot`.
 */
export function envelopeFor(command: Command, commandId: string, spot: Spot): CommandEnvelope {
  if (CONTROL_PLANE_COMMANDS.has(command.type)) {
    return { command_id: commandId, workspace: null, session: null, payload: command };
  }
  const scope = command.type === "attach" ? command : spot;
  return {
    command_id: commandId,
    workspace: scope.workspace,
    session: scope.session,
    payload: command,
  };
}

/**
 * Sends commands with `send` under fresh ids, doing what awaits each once it's accepted or
 * refused, unless a newer one superseded it, whose late outcome it leaves out, refusal and all,
 * until it arrives; a command sent while the link is down is refused with "Not connected".
 */
export class CommandDesk {
  readonly #deps: DeskDeps;
  #outcomes: Outcomes = NO_OUTCOMES;

  constructor(deps: DeskDeps) {
    this.#deps = deps;
  }

  /**
   * Whether `command` was sent, under a fresh id, at `sending`'s spot or else where the app is,
   * with `sending` awaiting its outcome; one sent while the link is down is refused with "Not
   * connected" at once.
   */
  send(command: Command, sending: Sending = {}): boolean {
    const { spot, ...awaited } = sending;
    const commandId = this.#deps.newId();
    this.#outcomes = awaiting(this.#outcomes, commandId, command.type, awaited);
    try {
      this.#deps.send(envelopeFor(command, commandId, spot ?? this.#deps.spot()));
    } catch (error) {
      if (!(error instanceof NotConnected)) {
        throw error;
      }
      this.answer({
        type: "command_refused",
        command_id: commandId,
        code: INVALID,
        message: NOT_CONNECTED,
      });
      return false;
    }
    return true;
  }

  /**
   * Do what awaits the command `outcome` answers, showing a refusal nothing awaiting took; the
   * outcome of a command a newer one superseded is left out, shown nowhere.
   */
  answer(outcome: CommandAccepted | CommandRefused): void {
    const [outcomes, awaited] = settleOutcome(this.#outcomes, outcome.command_id);
    this.#outcomes = outcomes;
    if (awaited === SUPERSEDED) {
      return;
    }
    if (outcome.type === "command_accepted") {
      awaited?.accepted?.(outcome);
      return;
    }
    if (!took(awaited, outcome)) {
      this.#deps.show(outcome);
    }
  }
}

/** Whether `awaited`, told of `refused`, took why it was refused, to show where the user looks. */
function took(awaited: Awaited | null, refused: CommandRefused): boolean {
  awaited?.refused?.();
  awaited?.code?.(refused.code);
  awaited?.why?.(refused.message);
  return awaited?.why !== undefined;
}
