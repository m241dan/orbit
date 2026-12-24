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

export interface ApprovalDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly inView: MeasureInView;
  readonly read: () => AppState;
}

/** Quiet: the decision was made elsewhere, or the request is no longer held. */
function ignoreRefusal(): void {}

/** `esc` doesn't answer, as the request waits for one. */
export class ApprovalControl {
  readonly #deps: ApprovalDeps;

  constructor(deps: ApprovalDeps) {
    this.#deps = deps;
  }

  keys(): Binding[] {
    const request = findHeld(this.#deps.read());
    if (request === null) {
      return [];
    }
    return listHeldChoices(request).map(({ key, decision, label }) => ({
      key,
      run: () => this.decide(request, decision),
      description: label,
    }));
  }

  /** What's returned stops measuring. */
  readonly place = (request: HeldRequest, card: Element): (() => void) => {
    const key = tellHeld(request);
    return this.#deps.inView(card, (ratio) =>
      this.#deps.dispatch({ kind: "heldPlaced", key, ratio }),
    );
  };

  readonly decide = (request: HeldRequest, decision: ApprovalDecision): void => {
    this.#deps.dispatch({ kind: "heldDecided", key: tellHeld(request) });
    this.#deps.desk.send(buildDecision(request, decision), { why: ignoreRefusal });
  };
}
