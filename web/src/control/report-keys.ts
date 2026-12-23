import type { Clipboard } from "../link/clipboard";
import { type AppEvent, type AppState, canOpenReports } from "../state/app";
import { copiedNote, copyFailedNote } from "../view/detail";
import { reportMarkdown } from "../view/reports";
import type { Binding } from "./bindings";
import type { Command, CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

export const OPEN_REPORTS_KEY = "ctrl+k";

export const DELETE_REPORT_KEY = "x";

export const COPY_REPORT_KEY = "y";

export const BACK_TO_REPORTS_KEY = "esc";

export interface ReportsDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
}

export class ReportsControl {
  readonly #deps: ReportsDeps;
  readonly #scroller = new HeldScroller();

  constructor(deps: ReportsDeps) {
    this.#deps = deps;
  }

  readonly attach = this.#scroller.attach;

  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "reportsHighlighted", index });
  };

  readonly askDelete = (): void => {
    this.#deps.dispatch({ kind: "reportDeleteAsked" });
  };

  readonly back = (): void => {
    this.#deps.dispatch({ kind: "reportsBack" });
  };

  open(state: AppState): void {
    if (!canOpenReports(state)) {
      return;
    }
    this.#deps.dispatch({ kind: "reportsOpened" });
    this.#send({ type: "list_reports" });
  }

  show(state: AppState, index: number): void {
    const report = state.reports.kind === "open" ? state.reports.reports[index] : undefined;
    if (report !== undefined) {
      this.#send({ type: "show_report", id: report.id });
    }
  }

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

  keys(state: AppState): Binding[] {
    return [{ key: OPEN_REPORTS_KEY, run: () => this.open(state), description: "Reports" }];
  }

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

  #confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  #reportKeys(state: AppState): Binding[] {
    return [
      ...bindMoves(this.#scroller.scroll, "letters"),
      { key: COPY_REPORT_KEY, run: () => this.copy(state), description: "Copy" },
      { key: BACK_TO_REPORTS_KEY, run: this.back, description: "Back" },
    ];
  }

  #send(command: Command, accepted?: () => void): void {
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(command, {
      ...(accepted === undefined ? {} : { accepted }),
      why: (message) => dispatch({ kind: "refusalShown", message }),
    });
  }
}
