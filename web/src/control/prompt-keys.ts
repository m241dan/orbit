/**
 * The prompt, as the TUI's `ChatPrompt` and `Frontend.submit` work: typing in it, jumping to it
 * and away, and sending its text to the conversational role it talks to; while the session viewed
 * is read-only, offering to make it the active one, as the TUI's `Frontend.activate` does.
 */

import { type AppEvent, type AppState, isViewedReadOnly, promptSubmission } from "../state/app";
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

/** What the prompt reaches: the desk to send through, and the app's state. */
export interface PromptDeps {
  readonly desk: CommandDesk;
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

  /** Select the prompt and focus its box, to type in it. */
  insert(): void {
    this.select();
    this.#focus?.focus();
  }

  /**
   * Do what sending the prompt in `state` does: while the session viewed is read-only, offer to
   * make it the active one; else as `promptSubmission` decides, nothing, a warning by the prompt,
   * or its message sent to the role it talks to, whose lane is busy from then, as the TUI's is,
   * until `BusyChanged` frees it or a refusal other than `busy` does. The text stays until the
   * prompt is accepted, and a refusal shows by the prompt.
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
    const { agent, lane, text } = submission;
    dispatch({ kind: "promptNoted", note: null });
    // Busy from now, not from BusyChanged, so a second prompt can't race the turn.
    dispatch({ kind: "laneMarked", lane, busy: true });
    this.#deps.desk.send(
      { type: "send_message", agent, text },
      {
        accepted: () => dispatch({ kind: "promptAccepted", text }),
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
