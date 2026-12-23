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

export type Command = CommandEnvelope["payload"];

export interface Spot {
  readonly workspace: string | null;
  readonly session: string | null;
}

export interface Sending extends Awaited {
  readonly spot?: Spot;
}

export interface DeskDeps {
  /** Throws `NotConnected` while the link is down. */
  readonly send: (envelope: CommandEnvelope) => void;
  readonly newId: () => string;
  readonly spot: () => Spot;
  /** Shows a refusal nothing awaiting it took. */
  readonly show: (refused: CommandRefused) => void;
}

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
 * Leaves out the late outcome of a command a newer one superseded, refusal and all; a command sent
 * while the link is down is refused with "Not connected" at once.
 */
export class CommandDesk {
  readonly #deps: DeskDeps;
  #outcomes: Outcomes = NO_OUTCOMES;

  constructor(deps: DeskDeps) {
    this.#deps = deps;
  }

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

function took(awaited: Awaited | null, refused: CommandRefused): boolean {
  awaited?.refused?.();
  awaited?.code?.(refused.code);
  awaited?.why?.(refused.message);
  return awaited?.why !== undefined;
}
