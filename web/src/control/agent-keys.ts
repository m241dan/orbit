import { type AppEvent, type AppState, findHighlightedAgent } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

export const CANCEL_AGENT_KEY = "c";

export interface AgentsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class AgentsControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;
  readonly #read: () => AppState;

  constructor(deps: AgentsDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
    this.#read = deps.read;
  }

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

  keys(): Binding[] {
    const highlighted = findHighlightedAgent(this.#read());
    if (highlighted === null) {
      return [];
    }
    const dispatch = this.#dispatch;
    return [
      { key: CANCEL_AGENT_KEY, run: () => this.cancel(highlighted), description: "Cancel agent" },
      { key: "esc", run: () => dispatch({ kind: "agentsEscaped" }), description: "Let go" },
      ...bindMoves((by) => dispatch({ kind: "agentMoved", by })),
    ];
  }
}
