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

export const SEND_KEY = "enter";

export interface PromptFocus {
  /** Puts the cursor at the end, so typing appends. */
  focus(): void;
  blur(): void;
}

export interface PickedAttachment {
  readonly name: string;
  readonly size: number;
  readonly arrayBuffer: () => Promise<ArrayBuffer>;
}

export interface PromptDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class PromptControl {
  readonly #deps: PromptDeps;
  #focus: PromptFocus | null = null;

  constructor(deps: PromptDeps) {
    this.#deps = deps;
  }

  /** Pass `null` once the box is gone. */
  readonly attach = (focus: PromptFocus | null): void => {
    this.#focus = focus;
  };

  readonly type = (text: string): void => {
    this.#deps.dispatch({ kind: "promptTyped", text });
  };

  /** Decides by names and sizes first, so it reads only the files it takes. */
  readonly attachFiles = async (files: readonly PickedAttachment[]): Promise<void> => {
    if (files.length === 0) {
      return;
    }
    const { accepted, note } = choosePromptAttaching(this.#deps.read(), files);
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

  readonly removeFile = (index: number): void => {
    this.#deps.dispatch({ kind: "promptFileRemoved", index });
  };

  insert(): void {
    this.#focus?.focus();
  }

  /**
   * The role's lane is busy from then until `BusyChanged` frees it or a refusal other than `busy`
   * does; the text and files stay until the prompt is accepted.
   */
  submit(): void {
    const state = this.#deps.read();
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

  choose(choice: string): void {
    const { activation } = this.#deps.read();
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "activationClosed" });
    const offered = activation?.choices.includes(choice) === true;
    if (choice !== ACTIVATE_CHOICE || !offered) {
      return;
    }
    this.#deps.desk.send(
      { type: "activate_session", session: activation.session },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  }

  offerKeys(): Binding[] {
    return [
      { key: "enter", run: () => this.choose(ACTIVATE_CHOICE), description: "Pick" },
      { key: "esc", run: () => this.choose(JUST_LOOK_CHOICE), description: "Just look" },
    ];
  }

  /**
   * Its `enter`, `shift+enter` and `esc` come after the conversation's, which take them but while
   * typing, and the prompt's box is the only place on the page to type in.
   */
  keys(): Binding[] {
    const insert = { key: "i", run: () => this.insert(), description: "Type" };
    const description = isViewedReadOnly(this.#deps.read()) ? "Make active" : "Send";
    return [
      { key: SEND_KEY, run: () => this.submit(), whileTyping: true, description },
      { key: "shift+enter", run: () => undefined, whileTyping: true },
      { key: "esc", run: () => this.#focus?.blur(), whileTyping: true, description: "Stop typing" },
      insert,
    ];
  }
}

/**
 * A `busy` refusal leaves the lane busy: another turn holds it, whose end `BusyChanged` reports.
 */
function freeLane(dispatch: (event: AppEvent) => void, lane: string, code: string): void {
  if (code !== BUSY) {
    dispatch({ kind: "laneMarked", lane, busy: false });
  }
}

async function readFile(picked: PickedAttachment): Promise<PromptFile> {
  const bytes = new Uint8Array(await picked.arrayBuffer());
  return {
    name: picked.name,
    mediaType: findMediaType(picked.name),
    size: bytes.length,
    content: encodeBase64(bytes),
  };
}

/** Kept under engines' argument limits. */
const BASE64_CHUNK = 0x8000;

function encodeBase64(bytes: Uint8Array): string {
  const chunks = Array.from({ length: Math.ceil(bytes.length / BASE64_CHUNK) }, (_, index) =>
    String.fromCharCode(...bytes.subarray(index * BASE64_CHUNK, (index + 1) * BASE64_CHUNK)),
  );
  return btoa(chunks.join(""));
}
