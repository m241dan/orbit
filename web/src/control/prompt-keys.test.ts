/** The prompt's keys, apart from the app. */

import { type AppState, INITIAL_STATE } from "../state/app";
import type { CommandDesk } from "./desk";
import { PromptControl, SEND_KEY } from "./prompt-keys";

test("the key the send button names is the one the selected prompt sends with", () => {
  const prompt = new PromptControl({ desk: {} as CommandDesk, dispatch: () => {} });
  const state: AppState = { ...INITIAL_STATE, selected: "prompt" };

  expect(prompt.keys(state).map(({ key, description }) => [key, description])).toContainEqual([
    SEND_KEY,
    "Send",
  ]);
});
