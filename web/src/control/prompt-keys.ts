/**
 * The prompt, as the TUI's `ChatPrompt` and `Frontend.submit` work: typing in it, jumping to it
 * and away, and sending its text to the conversational role it talks to.
 */

import {
  type AppEvent,
  type AppState,
  answeringIn,
  isPicking,
  isSeatBusy,
  isViewedReadOnly,
  promptSeat,
} from "../state/app";
import { busyNote } from "../view/prompt";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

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
   * Send the prompt's text in `state` to the role it talks to, unless it's blank or the session
   * is viewed read-only; while that role is busy, warn instead, naming the one answering. The
   * text stays until the prompt is accepted, and a refusal shows by the prompt.
   */
  submit(state: AppState): void {
    const text = state.prompt.text.trim();
    if (text === "" || isViewedReadOnly(state)) {
      return;
    }
    const seat = promptSeat(state);
    const dispatch = this.#deps.dispatch;
    if (isSeatBusy(state, seat)) {
      dispatch({ kind: "promptNoted", note: busyNote(seat.label, answeringIn(state, seat.lane)) });
      return;
    }
    dispatch({ kind: "promptNoted", note: null });
    this.#deps.desk.send(
      { type: "send_message", agent: seat.name, text },
      {
        accepted: () => dispatch({ kind: "promptAccepted", text }),
        why: (why) => dispatch({ kind: "promptNoted", note: why }),
        supersedes: true,
      },
    );
  }

  /**
   * The keys the prompt binds in `state`, viewing a session with no picker open: `i` jumps to
   * it, and while it's selected, even while typing, `enter` sends, `shift+enter` types no
   * newline, and `esc` stops typing.
   */
  keys(state: AppState): Binding[] {
    if (isPicking(state) || state.place.session === null) {
      return [];
    }
    const insert = { key: "i", run: () => this.insert(), description: "Type" };
    if (state.selected !== "prompt") {
      return [insert];
    }
    return [
      { key: "enter", run: () => this.submit(state), whileTyping: true, description: "Send" },
      { key: "shift+enter", run: () => undefined, whileTyping: true },
      { key: "esc", run: () => this.#focus?.blur(), whileTyping: true, description: "Stop typing" },
      insert,
    ];
  }
}
