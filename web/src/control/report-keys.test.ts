import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { listReports, openReports, REPORTS_CLOSED, showReport } from "../state/reports";
import { confirmDeleteReport } from "../view/confirm";
import type { Command } from "./desk";
import {
  BACK_TO_REPORTS_KEY,
  COPY_REPORT_KEY,
  DELETE_REPORT_KEY,
  deleteReport,
  OPEN_REPORTS_KEY,
  ReportsControl,
} from "./report-keys";

function control(refusal: string | null = null): {
  reports: ReportsControl;
  events: AppEvent[];
  sent: Command[];
} {
  const events: AppEvent[] = [];
  const sent: Command[] = [];
  const reports = new ReportsControl({
    dispatch: (event) => events.push(event),
    desk: {
      send: (command, sending) => {
        sent.push(command);
        if (refusal !== null) {
          sending?.why?.(refusal);
        }
        return true;
      },
    },
    clipboard: { writeText: () => new Promise(() => {}) },
  });
  return { reports, events, sent };
}

function sendDelete(refusal: string | null): AppEvent[] {
  const events: AppEvent[] = [];
  deleteReport(
    {
      dispatch: (event) => events.push(event),
      desk: {
        send: (command, sending) => {
          expect(command).toEqual({ type: "delete_report", id: 7 });
          if (refusal === null) {
            sending?.accepted?.({ type: "command_accepted", command_id: "c1" });
          } else {
            sending?.why?.(refusal);
          }
          return true;
        },
      },
    },
    7,
  );
  return events;
}

test("an accepted report delete forgets the report", () => {
  expect(sendDelete(null)).toEqual([{ kind: "reportDeleted", id: 7 }]);
});

test("a refused report delete shows its refusal", () => {
  expect(sendDelete("No such report")).toEqual([
    { kind: "refusalShown", message: "No such report" },
  ]);
});

const EMPTY: AppState = { ...INITIAL_STATE, reports: openReports(REPORTS_CLOSED) };
const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

test("ctrl+k opens the reports, asking for them, but not while typing", () => {
  const { reports, events, sent } = control();
  const [binding] = reports.keys(VIEWING);

  binding?.run();

  expect(binding).toMatchObject({ key: "ctrl+k", description: "Reports" });
  expect(binding?.whileTyping).toBeUndefined();
  expect(events).toEqual([{ kind: "reportsOpened" }]);
  expect(sent).toEqual([{ type: "list_reports" }]);
});

test("a refused request for the reports shows its refusal", () => {
  const { reports, events } = control("Not connected");

  reports.open(VIEWING);

  expect(events).toEqual([
    { kind: "reportsOpened" },
    { kind: "refusalShown", message: "Not connected" },
  ]);
});

test("the reports don't open, asking nothing, while no session is viewed", () => {
  const { reports, events, sent } = control();
  reports.open(INITIAL_STATE);
  expect([events, sent]).toEqual([[], []]);
});

test("opening the reports open asks nothing more", () => {
  const { reports, events, sent } = control();
  reports.open({ ...VIEWING, reports: openReports(REPORTS_CLOSED) });
  expect([events, sent]).toEqual([[], []]);
});

test("closed, the reports bind no keys, show nothing, copy nothing and delete nothing", () => {
  const { reports, events, sent } = control();

  reports.show(INITIAL_STATE, 0);
  reports.copy(INITIAL_STATE);
  reports.askDelete(INITIAL_STATE);

  expect(reports.openKeys(INITIAL_STATE)).toEqual([]);
  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("an empty list binds only moving and esc, and shows no row", () => {
  const { reports, sent } = control();

  reports.show(EMPTY, 0);

  expect(reports.openKeys(EMPTY).map(({ key }) => key)).toEqual(["j", "down", "k", "up", "esc"]);
  expect(sent).toEqual([]);
});

test("asking to delete with no report highlighted asks nothing", () => {
  const { reports, events } = control();
  reports.askDelete(EMPTY);
  expect(events).toEqual([]);
});

test("asking to delete the highlighted report opens its confirmation", () => {
  const { reports, events } = control();
  const summary = { id: 1, title: "Timings", author: "experimenter", time: "2026-01-01T00:00:00Z" };
  const listed = listReports(openReports(REPORTS_CLOSED), [summary]);

  reports.askDelete({ ...VIEWING, reports: listed });

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmDeleteReport(summary) }]);
});

test("the key the nav's Reports button names is the one opening the reports", () => {
  const { reports } = control();

  expect(reports.keys(VIEWING).map(({ key, description }) => [key, description])).toEqual([
    [OPEN_REPORTS_KEY, "Reports"],
  ]);
});

test("the keys the reports' Delete, Copy and Back buttons name are the ones the reports bind", () => {
  const { reports } = control();
  const summary = { id: 1, title: "Timings", author: "experimenter", time: "2026-01-01T00:00:00Z" };
  const listed = listReports(openReports(REPORTS_CLOSED), [summary]);
  const shown = showReport(listed, { ...summary, type: "report_shown", body: "It took 3s." });
  const described = (state: AppState) =>
    reports.openKeys(state).map(({ key, description }) => [key, description]);

  expect(described({ ...VIEWING, reports: listed })).toContainEqual([DELETE_REPORT_KEY, "Delete"]);
  expect(described({ ...VIEWING, reports: shown })).toEqual(
    expect.arrayContaining([
      [COPY_REPORT_KEY, "Copy"],
      [BACK_TO_REPORTS_KEY, "Back"],
    ]),
  );
});
