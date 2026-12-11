/**
 * The prompt's state: the text in it, the files attached to it, the note by it, and which role
 * answers in each busy lane, as `orbit.tui.view.seats` follows it.
 */

import type { EventEnvelope } from "../protocol";
import { checkAttaching, type PromptFile } from "../view/attachments";

/**
 * The prompt: its `text`, the `files` attached to it, the `note` by it, such as why a prompt or a
 * file was refused, and the role answering in each busy lane, by lane, where a message to it was
 * accepted.
 */
export interface PromptState {
  readonly text: string;
  readonly files: readonly PromptFile[];
  readonly note: string | null;
  readonly answering: Readonly<Record<string, string>>;
}

/** The prompt before anything's typed. */
export const NO_PROMPT: PromptState = { text: "", files: [], note: null, answering: {} };

/**
 * `prompt` once a prompt of `text`, trimmed, with the `files` attached, is accepted: cleared, text
 * and files, unless its text was edited or its files changed since.
 */
export function acceptPrompt(
  prompt: PromptState,
  text: string,
  files: readonly PromptFile[],
): PromptState {
  const same =
    prompt.text.trim() === text &&
    prompt.files.length === files.length &&
    prompt.files.every((file, index) => file === files[index]);
  return same ? { ...prompt, text: "", files: [], note: null } : prompt;
}

/**
 * `prompt` with each of `files` attached in turn that may join those attached before it, its note
 * saying why the first of the rest was refused, or none when all were attached; while it talks to
 * a role that takes no attachments, `refusal` says why, none attached.
 */
export function attachFiles(
  prompt: PromptState,
  files: readonly PromptFile[],
  refusal: string | null,
): PromptState {
  if (refusal !== null) {
    return { ...prompt, note: refusal };
  }
  const attached = files.reduce(
    (each: Pick<PromptState, "files" | "note">, file) => {
      const why = checkAttaching(each.files, file.name, file.size);
      return why === null
        ? { files: each.files.concat(file), note: each.note }
        : { files: each.files, note: each.note ?? why };
    },
    { files: prompt.files, note: null },
  );
  return { ...prompt, ...attached };
}

/** `prompt` without the file attached at `index`. */
export function removeFile(prompt: PromptState, index: number): PromptState {
  return { ...prompt, files: prompt.files.filter((_, each) => each !== index) };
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
