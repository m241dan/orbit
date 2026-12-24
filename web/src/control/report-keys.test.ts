import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { listReports, openReports, REPORTS_CLOSED, showReport } from "../state/reports";
import { confirmDeleteReport } from "../view/confirm";
import type { Command, Sending } from "./desk";
import {
  BACK_TO_REPORTS_KEY,
  COPY_REPORT_KEY,
  DELETE_REPORT_KEY,
  deleteReport,
  OPEN_REPORTS_KEY,
  ReportsControl,
} from "./report-keys";

function control(state: AppState): {
  reports: ReportsControl;
  events: AppEvent[];
  sent: Command[];
  sendings: (Sending | undefined)[];
} {
  const events: AppEvent[] = [];
  const sent: Command[] = [];
  const sendings: (Sending | undefined)[] = [];
  const reports = new ReportsControl({
    dispatch: (event) => events.push(event),
    desk: {
      send: (command, sending) => {
        sent.push(command);
        sendings.push(sending);
        return true;
      },
    },
    clipboard: { writeText: () => new Promise(() => {}) },
    read: () => state,
  });
  return { reports, events, sent, sendings };
}

test("an accepted report delete forgets the report, leaving a refusal to the desk", () => {
  const events: AppEvent[] = [];
  const sent: [Command, Sending | undefined][] = [];
  deleteReport(
    {
      dispatch: (event) => events.push(event),
      desk: { send: (command, sending) => sent.push([command, sending]) > 0 },
    },
    7,
  );
  sent[0]?.[1]?.accepted?.({ type: "command_accepted", command_id: "c1" });

  expect(sent).toEqual([[{ type: "delete_report", id: 7 }, { accepted: expect.any(Function) }]]);
  expect(events).toEqual([{ kind: "reportDeleted", id: 7 }]);
});

const EMPTY: AppState = { ...INITIAL_STATE, reports: openReports(REPORTS_CLOSED) };
const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

test("ctrl+k opens the reports, asking for them, but not while typing", () => {
  const { reports, events, sent } = control(VIEWING);
  const [binding] = reports.keys();

  binding?.run();

  expect(binding).toMatchObject({ key: "ctrl+k", description: "Reports" });
  expect(binding?.whileTyping).toBeUndefined();
  expect(events).toEqual([{ kind: "reportsOpened" }]);
  expect(sent).toEqual([{ type: "list_reports" }]);
});

test("the request for the reports leaves its refusal to the desk", () => {
  const { reports, sendings } = control(VIEWING);

  reports.open();

  expect(sendings).toEqual([undefined]);
});

test("the reports don't open, asking nothing, while no session is viewed", () => {
  const { reports, events, sent } = control(INITIAL_STATE);
  reports.open();
  expect([events, sent]).toEqual([[], []]);
});

test("opening the reports open asks nothing more", () => {
  const { reports, events, sent } = control({ ...VIEWING, reports: openReports(REPORTS_CLOSED) });
  reports.open();
  expect([events, sent]).toEqual([[], []]);
});

test("closed, the reports bind no keys, show nothing, copy nothing and delete nothing", () => {
  const { reports, events, sent } = control(INITIAL_STATE);

  reports.show(0);
  reports.copy();
  reports.askDelete();

  expect(reports.openKeys()).toEqual([]);
  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("an empty list binds only moving and esc, and shows no row", () => {
  const { reports, sent } = control(EMPTY);

  reports.show(0);

  expect(reports.openKeys().map(({ key }) => key)).toEqual(["j", "down", "k", "up", "esc"]);
  expect(sent).toEqual([]);
});

test("asking to delete with no report highlighted asks nothing", () => {
  const { reports, events } = control(EMPTY);
  reports.askDelete();
  expect(events).toEqual([]);
});

test("asking to delete the highlighted report opens its confirmation", () => {
  const summary = { id: 1, title: "Timings", author: "experimenter", time: "2026-01-01T00:00:00Z" };
  const listed = listReports(openReports(REPORTS_CLOSED), [summary]);
  const { reports, events } = control({ ...VIEWING, reports: listed });

  reports.askDelete();

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmDeleteReport(summary) }]);
});

test("the key the nav's Reports button names is the one opening the reports", () => {
  const { reports } = control(VIEWING);

  expect(reports.keys().map(({ key, description }) => [key, description])).toEqual([
    [OPEN_REPORTS_KEY, "Reports"],
  ]);
});

test("the keys the reports' Delete, Copy and Back buttons name are the ones the reports bind", () => {
  const summary = { id: 1, title: "Timings", author: "experimenter", time: "2026-01-01T00:00:00Z" };
  const listed = listReports(openReports(REPORTS_CLOSED), [summary]);
  const shown = showReport(listed, { ...summary, type: "report_shown", body: "It took 3s." });
  const described = (state: AppState) =>
    control(state)
      .reports.openKeys()
      .map(({ key, description }) => [key, description]);

  expect(described({ ...VIEWING, reports: listed })).toContainEqual([DELETE_REPORT_KEY, "Delete"]);
  expect(described({ ...VIEWING, reports: shown })).toEqual(
    expect.arrayContaining([
      [COPY_REPORT_KEY, "Copy"],
      [BACK_TO_REPORTS_KEY, "Back"],
    ]),
  );
});
