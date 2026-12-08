/**
 * Deciding on the consultations and agents' calls held for approval, as
 * `orbit.tui.view.approvals.ApprovalQueue` and the TUI's approval modal do: each choice's key or
 * button, on the card or the modal, the next one held asked about once one is decided.
 */

import type { MeasureInView } from "../link/inView";
import { type AppEvent, type AppState, findHeld } from "../state/app";
import {
  type ApprovalDecision,
  buildDecision,
  type HeldRequest,
  listHeldChoices,
  tellHeld,
} from "../view/approvals";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/**
 * What the approvals' controller reaches: the desk sending decisions, the app's state, and how
 * much of a card is in view.
 */
export interface ApprovalDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly inView: MeasureInView;
}

/** A refusal of a decision, already made elsewhere or on a request no longer held, is quiet. */
function ignoreRefusal(): void {}

/**
 * The card, and the modal while it shows, asking about the request held first: each of its
 * choices decided by its key or its button, which closes them, asks the next and sends the
 * decision. `esc` doesn't answer, as the request waits for one.
 */
export class ApprovalControl {
  readonly #deps: ApprovalDeps;

  constructor(deps: ApprovalDeps) {
    this.#deps = deps;
  }

  /** The keys bound in `state`: each choice the request asked about offers, by its key. */
  keys(state: AppState): Binding[] {
    const request = findHeld(state);
    if (request === null) {
      return [];
    }
    return listHeldChoices(request).map(({ key, decision, label }) => ({
      key,
      run: () => this.decide(request, decision),
      description: label,
    }));
  }

  /**
   * Measure how much of `card`, asking about `request`, is in view as it arrives, placing it as a
   * card alone or with the modal as well; what's returned stops measuring.
   */
  readonly place = (request: HeldRequest, card: Element): (() => void) => {
    const key = tellHeld(request);
    return this.#deps.inView(card, (ratio) =>
      this.#deps.dispatch({ kind: "heldPlaced", key, ratio }),
    );
  };

  /**
   * Close the card and modal asking about `request` and send the user's `decision` on it; a refusal,
   * such as for one another frontend decided first, says nothing.
   */
  readonly decide = (request: HeldRequest, decision: ApprovalDecision): void => {
    this.#deps.dispatch({ kind: "heldDecided", key: tellHeld(request) });
    this.#deps.desk.send(buildDecision(request, decision), { why: ignoreRefusal });
  };
}
