import {
  type AppEvent,
  type AppState,
  findPaging,
  findShownKey,
  findShownRole,
  listBrowsedEntries,
  listUnfilledRoles,
} from "../state/app";
import { isAtFirst } from "../view/browsing";
import { type AskedBy, requestEarlier } from "../view/history";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

export const CLOSE_DETAIL_KEY = "esc";

export interface BrowsingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class ConversationBrowsing {
  readonly #deps: BrowsingDeps;

  constructor(deps: BrowsingDeps) {
    this.#deps = deps;
  }

  readonly mark = (id: number): void => {
    this.#deps.dispatch({ kind: "entryMarked", id });
  };

  readonly toggle = (id: number): void => {
    this.#deps.dispatch({ kind: "entryToggled", id });
  };

  readonly toggleGroup = (id: number): void => {
    this.#deps.dispatch({ kind: "groupToggled", id });
  };

  earlier(by: AskedBy): void {
    const state = this.#deps.read();
    this.#ask(state, findShownRole(state), by);
  }

  fill(): void {
    const state = this.#deps.read();
    for (const role of listUnfilledRoles(state)) {
      this.#ask(state, role, "key");
    }
  }

  /**
   * A newer page of the same paging supersedes it, but one of another role's paging, or asked after
   * a Snapshot, doesn't, so a refusal from before that Snapshot reaches the state.
   */
  #ask(state: AppState, role: string | null, by: AskedBy): void {
    const request = requestEarlier(findPaging(state, role), by, role);
    if (request === null) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    const { generation } = state.conversation;
    dispatch({ kind: "earlierAsked", role });
    this.#deps.desk.send(request, {
      why: (why) => dispatch({ kind: "earlierRefused", role, why, generation }),
      supersedes: true,
      scope: `${generation}/${role ?? ""}`,
    });
  }

  keys(): Binding[] {
    const dispatch = this.#deps.dispatch;
    const step = (by: 1 | -1) => (by === 1 ? dispatch({ kind: "markMoved", by }) : this.#up());
    return [
      { key: "enter", run: () => dispatch({ kind: "conversationEntered" }), description: "Choose" },
      {
        key: CLOSE_DETAIL_KEY,
        run: () => dispatch({ kind: "conversationEscaped" }),
        description: "Close the detail pane, or clear the mark",
      },
      ...bindMoves(step),
    ];
  }

  #up(): void {
    const state = this.#deps.read();
    const shown = listBrowsedEntries(state);
    if (shown.length === 0 || isAtFirst(state.browsing, findShownKey(state), shown)) {
      this.earlier("key");
    } else {
      this.#deps.dispatch({ kind: "markMoved", by: -1 });
    }
  }
}
