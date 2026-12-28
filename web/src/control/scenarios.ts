import { type AppState, canApproveScenarios } from "../state/app";
import { canSendAnswer } from "../view/scenarios";
import type { CommandDesk } from "./desk";

interface ScenariosDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly read: () => AppState;
}

export class ScenarioApproval {
  readonly #desk: Pick<CommandDesk, "send">;
  readonly #read: () => AppState;

  constructor(deps: ScenariosDeps) {
    this.#desk = deps.desk;
    this.#read = deps.read;
  }

  readonly approve = (ids: readonly number[]): void => {
    const [first, ...rest] = ids;
    if (first === undefined || !canApproveScenarios(this.#read())) {
      return;
    }
    this.#desk.send({ type: "approve_scenarios", scenario_ids: [first, ...rest] });
  };

  readonly answer = (id: number, text: string): void => {
    if (!canSendAnswer(text) || !canApproveScenarios(this.#read())) {
      return;
    }
    this.#desk.send({ type: "answer_scenario", scenario_id: id, answer: text });
  };
}
