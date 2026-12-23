import type { EventEnvelope } from "../protocol";
import { checkAttaching, type PromptFile } from "../view/attachments";

export interface PromptState {
  readonly text: string;
  readonly files: readonly PromptFile[];
  readonly note: string | null;
  readonly answering: Readonly<Record<string, string>>;
}

export const NO_PROMPT: PromptState = { text: "", files: [], note: null, answering: {} };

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

export interface Attaching<F> {
  readonly accepted: readonly F[];
  readonly note: string | null;
}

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

export function attachFiles(
  prompt: PromptState,
  files: readonly PromptFile[],
  refusal: string | null,
): PromptState {
  const { accepted, note } = chooseAttaching(prompt.files, files, refusal);
  return { ...prompt, files: prompt.files.concat(accepted), note };
}

export function removeFile(prompt: PromptState, index: number): PromptState {
  return { ...prompt, files: prompt.files.filter((_, each) => each !== index) };
}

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

function answerInLane(
  answering: Readonly<Record<string, string>>,
  role: string,
  lane: string | undefined,
): Readonly<Record<string, string>> {
  return lane === undefined ? answering : { ...answering, [lane]: role };
}

function freeLane(
  answering: Readonly<Record<string, string>>,
  lane: string,
): Readonly<Record<string, string>> {
  return Object.fromEntries(Object.entries(answering).filter(([each]) => each !== lane));
}
