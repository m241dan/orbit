/**
 * The agents pane, as the TUI's `AgentsPane` and `AgentsList` work: the keys it binds while it's
 * selected, what clicking it and its rows' cancel buttons do, and cancelling an agent's work.
 */

import type { AppEvent, AppState } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

/** The key cancelling the highlighted agent. */
export const CANCEL_AGENT_KEY = "c";

/** What the agents pane reaches: the desk to send through, and the app's state. */
export interface AgentsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The agents pane through `deps`: its keys, its rows clicked and their cancel buttons. A refusal
 * of a cancel shows in the conversation, as the TUI shows a refusal nothing else takes.
 */
export class AgentsControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;

  constructor(deps: AgentsDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
  }

  /** Select the agents pane, as a click on it does. */
  readonly select = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "agents" });
  };

  /** Highlight the agent `id`, activating the pane, as a click on its row does. */
  readonly click = (id: string): void => {
    this.#dispatch({ kind: "agentClicked", id });
  };

  /** Ask to cancel the work of the agent `id`, sending `CancelAgent`, as the TUI does, unasked. */
  readonly cancel = (id: string): void => {
    const dispatch = this.#dispatch;
    this.#desk.send(
      { type: "cancel_agent", agent_id: id },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  };

  /**
   * The keys bound in `state`, with the agents pane selected: `enter` activates it; while it's
   * active `j`/`k` move its highlight, `c` cancels the highlighted agent's work, and `esc` leaves.
   */
  keys(state: AppState): Binding[] {
    if (state.selected !== "agents") {
      return [];
    }
    const dispatch = this.#dispatch;
    const pane = state.agentsPane;
    if (pane.focus === "left") {
      return [
        { key: "enter", run: () => dispatch({ kind: "agentsEntered" }), description: "Activate" },
      ];
    }
    const highlighted = pane.highlighted;
    return [
      {
        key: CANCEL_AGENT_KEY,
        run: () => {
          if (highlighted !== null) {
            this.cancel(highlighted);
          }
        },
        description: "Cancel agent",
      },
      { key: "esc", run: () => dispatch({ kind: "agentsEscaped" }), description: "Leave" },
      ...bindMoves((by) => dispatch({ kind: "agentMoved", by })),
    ];
  }
}
