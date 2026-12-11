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

/** Which of the files offered may be attached: those `accepted`, and the `note` saying why the first of the rest was refused. */
export interface Attaching<F> {
  readonly accepted: readonly F[];
  readonly note: string | null;
}

/**
 * Which of `files` may join those `attached`, by their names and sizes alone: each in turn that
 * may join those attached and those accepted before it, the note saying why the first of the rest
 * was refused, or none when all were accepted; while the prompt talks to a role that takes no
 * attachments, `refusal` says why, none accepted.
 */
export function chooseAttaching<F extends Pick<PromptFile, "name" | "size">>(
  attached: readonly Pick<PromptFile, "size">[],
  files: readonly F[],
  refusal: string | null,
): Attaching<F> {
  if (refusal !== null) {
    return { accepted: [], note: refusal };
  }
  return files.reduce(
    (each: Attaching<F>, file) => {
      const why = checkAttaching([...attached, ...each.accepted], file.name, file.size);
      return why === null
        ? { accepted: each.accepted.concat(file), note: each.note }
        : { accepted: each.accepted, note: each.note ?? why };
    },
    { accepted: [], note: null },
  );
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
  const { accepted, note } = chooseAttaching(prompt.files, files, refusal);
  return { ...prompt, files: prompt.files.concat(accepted), note };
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
