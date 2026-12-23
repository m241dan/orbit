import type { AppEvent, AppState } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

export const CANCEL_AGENT_KEY = "c";

export interface AgentsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

export class AgentsControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;

  constructor(deps: AgentsDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
  }

  readonly select = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "agents" });
  };

  readonly click = (id: string): void => {
    this.#dispatch({ kind: "agentClicked", id });
  };

  readonly cancel = (id: string): void => {
    const dispatch = this.#dispatch;
    this.#desk.send(
      { type: "cancel_agent", agent_id: id },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  };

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
