/**
 * The prompt, as the TUI's `ChatPrompt` and `Frontend.submit` work: typing in it, jumping to it
 * and away, attaching files to it, and sending its text and files to the conversational role it
 * talks to; while the session viewed is read-only, offering to make it the active one, as the
 * TUI's `Frontend.activate` does.
 */

import {
  type AppEvent,
  type AppState,
  choosePromptAttaching,
  isViewedReadOnly,
  promptSubmission,
} from "../state/app";
import { findMediaType, listAttachments, type PromptFile } from "../view/attachments";
import { BUSY } from "../view/outcomes";
import { ACTIVATE_CHOICE, JUST_LOOK_CHOICE } from "../view/sessions";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** The key sending the prompt's text, while it's selected. */
export const SEND_KEY = "enter";

/** What focuses the prompt's box and lets it go, which its widget hands over while it's shown. */
export interface PromptFocus {
  /** Focus the box, its cursor at the end, so typing appends. */
  focus(): void;
  /** Let go of the box's focus, so keys go to the app again. */
  blur(): void;
}

/**
 * A file picked or dropped to attach, as a `File` is: its name, its size in bytes, and a way to
 * read its bytes.
 */
export interface PickedAttachment {
  readonly name: string;
  readonly size: number;
  readonly arrayBuffer: () => Promise<ArrayBuffer>;
}

/** What the prompt reaches: the desk to send through, and the app's state. */
export interface PromptDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The prompt through `deps`: its keys, typing in it, and sending its text, focusing its box
 * through the focus it's attached to.
 */
export class PromptControl {
  readonly #deps: PromptDeps;
  #focus: PromptFocus | null = null;

  constructor(deps: PromptDeps) {
    this.#deps = deps;
  }

  /** Focus the box through `focus` from now on; none for `null`, once the box is gone. */
  readonly attach = (focus: PromptFocus | null): void => {
    this.#focus = focus;
  };

  /** Select the prompt, as focusing its box does. */
  readonly select = (): void => {
    this.#deps.dispatch({ kind: "windowSelected", window: "prompt" });
  };

  /** Have the prompt hold `text`, as typing or pasting in it does. */
  readonly type = (text: string): void => {
    this.#deps.dispatch({ kind: "promptTyped", text });
  };

  /**
   * Attach those of the `files` picked or dropped that the prompt in `state` takes, deciding by
   * their names and sizes before reading only those it takes, its note saying why the first of
   * the rest isn't attached, or that one can't be read.
   */
  readonly attachFiles = async (
    state: AppState,
    files: readonly PickedAttachment[],
  ): Promise<void> => {
    if (files.length === 0) {
      return;
    }
    const { accepted, note } = choosePromptAttaching(state, files);
    if (accepted.length === 0) {
      this.#deps.dispatch({ kind: "promptNoted", note });
      return;
    }
    const settled = await Promise.allSettled(accepted.map(readFile));
    const read = settled.flatMap((each) => (each.status === "fulfilled" ? [each.value] : []));
    const failed = settled.find(
      (each): each is PromiseRejectedResult => each.status === "rejected",
    );
    const unread =
      failed === undefined ? null : `Can't read the files attached: ${String(failed.reason)}`;
    this.#deps.dispatch({ kind: "promptFilesAttached", files: read, note: note ?? unread });
  };

  /** Remove the file attached to the prompt at `index`. */
  readonly removeFile = (index: number): void => {
    this.#deps.dispatch({ kind: "promptFileRemoved", index });
  };

  /** Select the prompt and focus its box, to type in it. */
  insert(): void {
    this.select();
    this.#focus?.focus();
  }

  /**
   * Do what sending the prompt in `state` does: while the session viewed is read-only, offer to
   * make it the active one; else as `promptSubmission` decides, nothing, a warning by the prompt,
   * or its message, with the files attached, sent to the role it talks to, whose lane is busy
   * from then, as the TUI's is, until `BusyChanged` frees it or a refusal other than `busy` does.
   * The text and files stay until the prompt is accepted, and a refusal shows by the prompt.
   */
  submit(state: AppState): void {
    if (isViewedReadOnly(state)) {
      this.#deps.dispatch({ kind: "activationAsked" });
      return;
    }
    const submission = promptSubmission(state);
    if (submission.kind === "none") {
      return;
    }
    const dispatch = this.#deps.dispatch;
    if (submission.kind === "warn") {
      dispatch({ kind: "promptNoted", note: submission.note });
      return;
    }
    const { agent, lane, text, files } = submission;
    dispatch({ kind: "promptNoted", note: null });
    // Busy from now, not from BusyChanged, so a second prompt can't race the turn.
    dispatch({ kind: "laneMarked", lane, busy: true });
    const attachments = files.length === 0 ? {} : { attachments: listAttachments(files) };
    this.#deps.desk.send(
      { type: "send_message", agent, text, ...attachments },
      {
        accepted: () => dispatch({ kind: "promptAccepted", text, files }),
        why: (why) => dispatch({ kind: "promptNoted", note: why }),
        code: (code) => freeLane(dispatch, lane, code),
        supersedes: true,
      },
    );
  }

  /**
   * Close the offer to make the session viewed the active one, open in `state`, picking `choice`:
   * making it the active one, if it offers that, sends `ActivateSession`, the conversation saying
   * why if it's refused.
   */
  choose(state: AppState, choice: string): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "activationClosed" });
    const offered = state.activation?.choices.includes(choice) === true;
    if (choice !== ACTIVATE_CHOICE || !offered) {
      return;
    }
    this.#deps.desk.send(
      { type: "activate_session", session: state.activation.session },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  }

  /**
   * The keys of the offer to make the session viewed the active one, open in `state`: `enter`
   * makes it the active one, if it's offered, and `esc` just looks.
   */
  offerKeys(state: AppState): Binding[] {
    return [
      { key: "enter", run: () => this.choose(state, ACTIVATE_CHOICE), description: "Pick" },
      { key: "esc", run: () => this.choose(state, JUST_LOOK_CHOICE), description: "Just look" },
    ];
  }

  /**
   * The keys the prompt binds in `state`: `i` jumps to it, and while it's selected, even while
   * typing, `enter` sends, or offers to make the session viewed the active one while it's
   * read-only, `shift+enter` types no newline, and `esc` stops typing.
   */
  keys(state: AppState): Binding[] {
    const insert = { key: "i", run: () => this.insert(), description: "Type" };
    if (state.selected !== "prompt") {
      return [insert];
    }
    const description = isViewedReadOnly(state) ? "Make active" : "Send";
    return [
      { key: SEND_KEY, run: () => this.submit(state), whileTyping: true, description },
      { key: "shift+enter", run: () => undefined, whileTyping: true },
      { key: "esc", run: () => this.#focus?.blur(), whileTyping: true, description: "Stop typing" },
      insert,
    ];
  }
}

/**
 * Free `lane` once a prompt to it is refused for the reason `code` names, or isn't sent, unless
 * it was refused as busy: another turn holds the lane, whose end `BusyChanged` reports.
 */
function freeLane(dispatch: (event: AppEvent) => void, lane: string, code: string): void {
  if (code !== BUSY) {
    dispatch({ kind: "laneMarked", lane, busy: false });
  }
}

/** The file `picked`, read: its name, media type, size and content in base64. */
async function readFile(picked: PickedAttachment): Promise<PromptFile> {
  const bytes = new Uint8Array(await picked.arrayBuffer());
  return {
    name: picked.name,
    mediaType: findMediaType(picked.name),
    size: bytes.length,
    content: encodeBase64(bytes),
  };
}

/** How many bytes go to `String.fromCharCode` at once, kept under engines' argument limits. */
const BASE64_CHUNK = 0x8000;

/** `bytes` in base64. */
function encodeBase64(bytes: Uint8Array): string {
  const chunks = Array.from({ length: Math.ceil(bytes.length / BASE64_CHUNK) }, (_, index) =>
    String.fromCharCode(...bytes.subarray(index * BASE64_CHUNK, (index + 1) * BASE64_CHUNK)),
  );
  return btoa(chunks.join(""));
}
