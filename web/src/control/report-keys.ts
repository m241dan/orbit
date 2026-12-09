/**
 * Browsing the workspace's reports, as `orbit.tui.view.reports.ReportShelf` and the TUI's
 * reports modals do: `ctrl+k` opening them, the list's keys and a report's, and what each sends.
 */

import type { Clipboard } from "../link/clipboard";
import { type AppEvent, type AppState, canOpenReports } from "../state/app";
import { copiedNote, copyFailedNote } from "../view/detail";
import { reportMarkdown } from "../view/reports";
import type { Binding } from "./bindings";
import type { Command, CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

/** The key opening the reports while a session is viewed. */
export const OPEN_REPORTS_KEY = "ctrl+k";

/** The key deleting the report highlighted in the list. */
export const DELETE_REPORT_KEY = "x";

/** The key copying the report shown. */
export const COPY_REPORT_KEY = "y";

/** The key going back from the report shown to the list. */
export const BACK_TO_REPORTS_KEY = "esc";

/** What the reports reach: the desk asking for them, the app's state, and the clipboard. */
export interface ReportsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
}

/**
 * Opens the workspace's reports and asks for them through `deps`, shows one, copies it and
 * deletes one once the user confirms; a refusal shows in the conversation, as the TUI's does.
 */
export class ReportsControl {
  readonly #deps: ReportsDeps;
  readonly #scroller = new HeldScroller();

  constructor(deps: ReportsDeps) {
    this.#deps = deps;
  }

  /** Scroll the report shown through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = this.#scroller.attach;

  /** Highlight row `index` of the list, as focusing it does. */
  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "reportsHighlighted", index });
  };

  /** Ask whether to delete the report highlighted, as `x` does. */
  readonly askDelete = (): void => {
    this.#deps.dispatch({ kind: "reportDeleteAsked" });
  };

  /** Go back: from a report shown or the confirmation to the list, else out of it. */
  readonly back = (): void => {
    this.#deps.dispatch({ kind: "reportsBack" });
  };

  /**
   * Open the list and ask for the reports to fill it, unless `state` says they may not open, as
   * while they're open already.
   */
  open(state: AppState): void {
    if (!canOpenReports(state)) {
      return;
    }
    this.#deps.dispatch({ kind: "reportsOpened" });
    this.#send({ type: "list_reports" });
  }

  /** Ask for the report on row `index` of the list open in `state`, to show it. */
  show(state: AppState, index: number): void {
    const report = state.reports.kind === "open" ? state.reports.reports[index] : undefined;
    if (report !== undefined) {
      this.#send({ type: "show_report", id: report.id });
    }
  }

  /** Answer whether to delete the report `state` asks of: delete it if `confirmed`. */
  answer(state: AppState, confirmed: boolean): void {
    const reports = state.reports;
    this.#deps.dispatch({ kind: "reportDeleteAnswered" });
    if (!confirmed || reports.kind !== "open" || reports.box.kind !== "deleting") {
      return;
    }
    const id = reports.box.report.id;
    this.#send({ type: "delete_report", id }, () =>
      this.#deps.dispatch({ kind: "reportDeleted", id }),
    );
  }

  /** Copy the report shown in `state` to the clipboard, saying that it did, or why it couldn't. */
  copy(state: AppState): void {
    const reports = state.reports;
    if (reports.kind !== "open" || reports.box.kind !== "showing") {
      return;
    }
    const text = reportMarkdown(reports.box.report);
    const note = (said: string) => this.#deps.dispatch({ kind: "reportNoted", note: said });
    this.#deps.clipboard.writeText(text).then(
      () => note(copiedNote(text)),
      (error: unknown) => note(copyFailedNote(error)),
    );
  }

  /** The key opening the reports in `state`; the app binds it only while viewing a session. */
  keys(state: AppState): Binding[] {
    return [{ key: OPEN_REPORTS_KEY, run: () => this.open(state), description: "Reports" }];
  }

  /**
   * The keys of the reports open in `state`: a report's while one shows, the confirmation's
   * while it asks, else the list's.
   */
  openKeys(state: AppState): Binding[] {
    const reports = state.reports;
    if (reports.kind === "closed") {
      return [];
    }
    switch (reports.box.kind) {
      case "showing":
        return this.#reportKeys(state);
      case "deleting":
        return this.#confirmKeys(state);
      case "list":
        return this.#listKeys(state, reports.highlighted);
    }
  }

  /** The list's keys in `state`: moving, `enter` showing the report `highlighted`, `x` deleting it. */
  #listKeys(state: AppState, highlighted: number | null): Binding[] {
    const dispatch = this.#deps.dispatch;
    const keys: Binding[] = [
      ...bindMoves((by) => dispatch({ kind: "reportsMoved", by })),
      { key: "esc", run: this.back, description: "Close" },
    ];
    if (highlighted === null) {
      return keys;
    }
    return [
      { key: "enter", run: () => this.show(state, highlighted), description: "Show" },
      { key: DELETE_REPORT_KEY, run: this.askDelete, description: "Delete" },
      ...keys,
    ];
  }

  /** The delete confirmation's keys in `state`: `y` deletes, `n` and `esc` don't. */
  #confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  /** A report's keys in `state`: `j`/`k` scroll it, `y` copies it and `esc` goes back. */
  #reportKeys(state: AppState): Binding[] {
    return [
      ...bindMoves(this.#scroller.scroll, "letters"),
      { key: COPY_REPORT_KEY, run: () => this.copy(state), description: "Copy" },
      { key: BACK_TO_REPORTS_KEY, run: this.back, description: "Back" },
    ];
  }

  /** Send `command`, doing `accepted` once it's accepted; a refusal shows in the conversation. */
  #send(command: Command, accepted?: () => void): void {
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(command, {
      ...(accepted === undefined ? {} : { accepted }),
      why: (message) => dispatch({ kind: "refusalShown", message }),
    });
  }
}
