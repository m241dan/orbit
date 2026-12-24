import type { Clipboard } from "../link/clipboard";
import { type AppEvent, type AppState, canOpenReports } from "../state/app";
import { findHighlightedReport } from "../state/reports";
import { confirmDeleteReport } from "../view/confirm";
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

function showRefusal(dispatch: (event: AppEvent) => void): (message: string) => void {
  return (message) => dispatch({ kind: "refusalShown", message });
}

export function deleteReport(deps: Pick<ReportsDeps, "desk" | "dispatch">, id: number): void {
  const dispatch = deps.dispatch;
  deps.desk.send(
    { type: "delete_report", id },
    { accepted: () => dispatch({ kind: "reportDeleted", id }), why: showRefusal(dispatch) },
  );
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

  askDelete(state: AppState): void {
    const report = findHighlightedReport(state.reports);
    if (report !== null) {
      this.#deps.dispatch({ kind: "confirmOpened", confirm: confirmDeleteReport(report) });
    }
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
      { key: DELETE_REPORT_KEY, run: () => this.askDelete(state), description: "Delete" },
      ...keys,
    ];
  }

  #reportKeys(state: AppState): Binding[] {
    return [
      ...bindMoves(this.#scroller.scroll, "letters"),
      { key: COPY_REPORT_KEY, run: () => this.copy(state), description: "Copy" },
      { key: BACK_TO_REPORTS_KEY, run: this.back, description: "Back" },
    ];
  }

  #send(command: Command): void {
    this.#deps.desk.send(command, { why: showRefusal(this.#deps.dispatch) });
  }
}
