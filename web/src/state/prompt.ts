/**
 * The prompt's state: the text in it, the note by it, and which role answers in each busy lane,
 * as `orbit.tui.view.seats` follows it.
 */

import type { EventEnvelope } from "../protocol";

/**
 * The prompt: its `text`, the `note` by it, such as why a prompt was refused, and the role
 * answering in each busy lane, by lane, where a message to it was accepted.
 */
export interface PromptState {
  readonly text: string;
  readonly note: string | null;
  readonly answering: Readonly<Record<string, string>>;
}

/** The prompt before anything's typed. */
export const NO_PROMPT: PromptState = { text: "", note: null, answering: {} };

/** `prompt` once a prompt of `text`, trimmed, is accepted: cleared, unless it was edited since. */
export function acceptPrompt(prompt: PromptState, text: string): PromptState {
  return prompt.text.trim() === text ? { ...prompt, text: "", note: null } : prompt;
}

/**
 * `answering` once the session viewed sends `payload` live, its conversational roles answering
 * in `lanes`, by role: a message sent to one of them has it answer in its lane, and a lane
 * that's free has no one answering there.
 */
export function stepAnswering(
  answering: Readonly<Record<string, string>>,
  payload: EventEnvelope["payload"],
  lanes: Readonly<Record<string, string>>,
): Readonly<Record<string, string>> {
  if (payload.type === "message_sent") {
    return answerInLane(answering, payload.agent, lanes[payload.agent]);
  }
  if (payload.type === "busy_changed" && !payload.busy) {
    return freeLane(answering, payload.lane ?? "work");
  }
  return answering;
}

/** `answering` with `role` answering in `lane`; the very same for a role in no lane known. */
function answerInLane(
  answering: Readonly<Record<string, string>>,
  role: string,
  lane: string | undefined,
): Readonly<Record<string, string>> {
  return lane === undefined ? answering : { ...answering, [lane]: role };
}

/** `answering` with no one answering in `lane`. */
function freeLane(
  answering: Readonly<Record<string, string>>,
  lane: string,
): Readonly<Record<string, string>> {
  return Object.fromEntries(Object.entries(answering).filter(([each]) => each !== lane));
}
