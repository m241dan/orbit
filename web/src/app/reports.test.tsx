/** The workspace's reports in the app: listed by ctrl+k, shown, copied, deleted and closed. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { Clipboard } from "../link/clipboard";
import type { CommandEnvelope } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { Markdown } from "../ui/Markdown";
import { App } from "./App";
import { startLink } from "./connect";

vi.mock("../ui/Markdown", async (importActual) => {
  const actual = await importActual<typeof import("../ui/Markdown")>();
  return { ...actual, Markdown: vi.fn(actual.Markdown) };
});

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** A clipboard that records what's written to it, refusing with `refusal` if given. */
function fakeClipboard(refusal: Error | null = null): Clipboard & { written: string[] } {
  const written: string[] = [];
  return {
    written,
    writeText: async (text) => {
      if (refusal !== null) {
        throw refusal;
      }
      written.push(text);
    },
  };
}

/** The app over fake sockets copying to `clipboard`, viewing s1 on w1. */
function viewing(clipboard: Clipboard = fakeClipboard()): Socket {
  const fakes = fakeDeps();
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={newId} clipboard={clipboard} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const workspaces = [
    { id: "w1", label: "mine", sessions: [{ id: "s1", name: "today", active: true }] },
  ];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
  return socket;
}

const WHEN = "2026-10-25T12:00:00Z";
const TIMINGS = { id: 1, title: "Timings", author: "experimenter", time: WHEN };
const MEMORY = { id: 2, title: "Memory", author: "planner", time: WHEN };
const LATEST = { id: 3, title: "Latest", author: "planner", time: "2026-10-26T09:00:00Z" };
const SHOWN = { ...TIMINGS, type: "report_shown", body: "It took **3s**." };

/** Press `key` on the page, held with ctrl if `ctrl`. */
function press(key: string, ctrl = false): void {
  fireEvent.keyDown(document.activeElement ?? document.body, {
    key,
    ctrlKey: ctrl,
    code: `Key${key.toUpperCase()}`,
  });
}

/** The commands the app sent on `socket`, from the reports. */
function listReportCommands(socket: Socket): CommandEnvelope["payload"][] {
  const types = new Set(["list_reports", "show_report", "delete_report"]);
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((payload) => types.has(payload.type));
}

/** The id of the command sent last on `socket`. */
function findLastCommandId(socket: Socket): string {
  return socket().commands().at(-1)?.command_id ?? "";
}

/** The list of reports, if it shows. */
function findList(): HTMLElement | null {
  return screen.queryByRole("dialog", { name: "Reports" });
}

/** The rows of the list of reports. */
function listRows(): string[] {
  const list = findList();
  return list === null
    ? []
    : within(list)
        .queryAllByRole("listitem")
        .map((row) => row.textContent ?? "");
}

/** The row highlighted in the list of reports. */
function findHighlighted(): string | null {
  return findList()?.querySelector("[aria-current='true']")?.textContent ?? null;
}

/** The report shown, if one is. */
function findReport(): HTMLElement | null {
  return screen.queryByRole("dialog", { name: /^Report \d/ });
}

/** The app viewing s1, its reports opened by ctrl+k and listed newest first. */
function openListed(clipboard?: Clipboard): Socket {
  const socket = viewing(clipboard);
  press("k", true);
  receive(socket, { type: "reports_listed", reports: [LATEST, MEMORY, TIMINGS] });
  return socket;
}

/** The app viewing s1 with the report Timings shown over its reports. */
function showing(clipboard?: Clipboard): Socket {
  const socket = openListed(clipboard);
  press("j");
  press("j");
  press("Enter");
  receive(socket, SHOWN);
  return socket;
}

test("ctrl+k asks for the reports and lists them newest first, the first highlighted", () => {
  const socket = openListed();

  expect(listReportCommands(socket)).toEqual([{ type: "list_reports" }]);
  expect(listRows()).toEqual([
    "Latest · planner · 2026-10-26",
    "Memory · planner · 2026-10-25",
    "Timings · experimenter · 2026-10-25",
  ]);
  expect(findHighlighted()).toBe("Latest · planner · 2026-10-26");
});

test("the list says there are no reports while none is listed", () => {
  const socket = viewing();
  press("k", true);
  receive(socket, { type: "reports_listed", reports: [] });
  expect(within(findList() as HTMLElement).getByText("No reports yet.")).toBeTruthy();
});

test("ctrl+k does nothing while typing in the prompt", () => {
  viewing();
  act(() => screen.getByRole("textbox").focus());
  press("k", true);
  expect(findList()).toBeNull();
});

test("the nav's Reports button opens the reports too", () => {
  const socket = viewing();
  fireEvent.click(screen.getByRole("button", { name: "Reports" }));
  expect(findList()).not.toBeNull();
  expect(listReportCommands(socket)).toEqual([{ type: "list_reports" }]);
});

/** The nav's Reports button. */
function findReportsButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Reports" }) as HTMLButtonElement;
}

test("the Reports button is enabled while viewing a session with nothing over it", () => {
  viewing();
  expect(findReportsButton().disabled).toBe(false);
});

test.each<[string, () => void]>([
  ["the session picker", () => press("p", true)],
  [
    "the workspace picker",
    () => fireEvent.keyDown(document.body, { key: "w", altKey: true, code: "KeyW" }),
  ],
])("under %s, the Reports button is disabled and opens nothing", (_cover, open) => {
  const socket = viewing();
  open();
  fireEvent.click(findReportsButton());
  expect(findReportsButton().disabled).toBe(true);
  expect(listReportCommands(socket)).toEqual([]);
});

test("a new report listed keeps the highlight on its report", () => {
  const socket = viewing();
  press("k", true);
  receive(socket, { type: "reports_listed", reports: [MEMORY, TIMINGS] });
  press("down");
  receive(socket, { type: "reports_listed", reports: [LATEST, MEMORY, TIMINGS] });
  expect(findHighlighted()).toBe("Timings · experimenter · 2026-10-25");
});

test("enter asks for the report highlighted and shows its body as markdown", () => {
  const socket = showing();

  expect(listReportCommands(socket).at(-1)).toEqual({ type: "show_report", id: 1 });
  const report = findReport() as HTMLElement;
  expect(report.getAttribute("aria-labelledby")).toBeTruthy();
  expect(within(report).getByRole("heading", { name: "Report 1 · experimenter · 2026-10-25" }));
  expect(within(report).getByRole("heading", { name: "Timings" }).tagName).toBe("H1");
  expect(within(report).getByText("3s").tagName).toBe("STRONG");
});

test("a click on a row shows its report, and focusing one highlights it", () => {
  const socket = openListed();
  const row = screen.getByRole("button", { name: /^Memory/ });
  fireEvent.focus(row);
  expect(findHighlighted()).toBe("Memory · planner · 2026-10-25");
  fireEvent.click(row);
  expect(listReportCommands(socket).at(-1)).toEqual({ type: "show_report", id: 2 });
});

test("a click on another row while a report shows shows that report beside the list", () => {
  const socket = showing();
  fireEvent.click(screen.getByRole("button", { name: /^Memory/ }));
  expect(listReportCommands(socket).at(-1)).toEqual({ type: "show_report", id: 2 });

  receive(socket, { ...MEMORY, type: "report_shown", body: "It used 2GB." });

  const report = findReport() as HTMLElement;
  expect(within(report).getByRole("heading", { name: "Memory" })).toBeTruthy();
  expect(within(report).queryByRole("heading", { name: "Timings" })).toBeNull();
  expect(findHighlighted()).toBe("Memory · planner · 2026-10-25");
});

test("y copies the report shown, saying so", async () => {
  const clipboard = fakeClipboard();
  showing(clipboard);

  await act(async () => press("y"));

  expect(clipboard.written).toEqual(["# Timings\n\nIt took **3s**."]);
  expect(within(findReport() as HTMLElement).getByRole("status").textContent).toBe(
    "Copied 3 lines",
  );
});

test("a clipboard refusing the copy shows its error", async () => {
  showing(fakeClipboard(new Error("denied")));

  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Copy" })));

  expect(within(findReport() as HTMLElement).getByRole("status").textContent).toBe(
    "Couldn't copy: Error: denied",
  );
});

test("x then y deletes the report highlighted, which leaves the list once accepted", () => {
  const socket = openListed();
  press("j");
  press("x");
  const confirm = screen.getByRole("alertdialog", { name: "Delete report" });
  expect(confirm.textContent).toContain("Delete the report 'Memory'? This can't be undone.");

  press("y");

  expect(listReportCommands(socket).at(-1)).toEqual({ type: "delete_report", id: 2 });
  expect(screen.queryByRole("alertdialog")).toBeNull();
  receive(socket, { type: "command_accepted", command_id: findLastCommandId(socket) }, null);
  expect(listRows()).toEqual([
    "Latest · planner · 2026-10-26",
    "Timings · experimenter · 2026-10-25",
  ]);
  expect(findHighlighted()).toBe("Timings · experimenter · 2026-10-25");
});

test("the Delete button asks to delete the report highlighted, as x does", () => {
  openListed();
  press("j");

  fireEvent.click(within(findList() as HTMLElement).getByRole("button", { name: "Delete" }));

  const confirm = screen.getByRole("alertdialog", { name: "Delete report" });
  expect(confirm.textContent).toContain("Delete the report 'Memory'? This can't be undone.");
});

test("the Delete button is disabled while no report is listed, and shows its key", () => {
  const socket = viewing();
  press("k", true);
  receive(socket, { type: "reports_listed", reports: [] });

  const remove = within(findList() as HTMLElement).getByRole("button", { name: "Delete" });
  expect((remove as HTMLButtonElement).disabled).toBe(true);
  expect(remove.title).toBe("Delete (x)");
});

test("the reports fill the centre column as a page, the report shown beside the list", () => {
  showing();

  const list = findList() as HTMLElement;
  const report = findReport() as HTMLElement;
  expect(list.parentElement).toBe(report.parentElement);
  expect(list.parentElement?.className).toBe("page reports-page");
  expect(list.parentElement?.parentElement?.tagName).toBe("MAIN");
  expect(screen.getByRole("navigation")).toBeTruthy();
  expect(within(report).getByRole("button", { name: "Copy" }).title).toBe("Copy (y)");
});

test("the page keeps room for a report while none is shown", () => {
  openListed();

  const page = (findList() as HTMLElement).parentElement as HTMLElement;
  expect(page.lastElementChild?.className).toBe("report-pane");
  expect(findReport()).toBeNull();
});

test("n and esc keep the report asked about", () => {
  const socket = openListed();
  press("x");
  press("n");
  press("x");
  fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listReportCommands(socket)).toEqual([{ type: "list_reports" }]);
  expect(listRows()).toHaveLength(3);
});

test("a refusal shows in the conversation, as the TUI's does", () => {
  const socket = openListed();
  press("x");
  press("y");
  receive(
    socket,
    {
      type: "command_refused",
      command_id: findLastCommandId(socket),
      code: "unknown",
      message: "No report 3.",
    },
    null,
  );
  expect(screen.getByText("No report 3.")).toBeTruthy();
  expect(listRows()).toHaveLength(3);
});

test("esc steps back from the report to the list, then closes it", () => {
  showing();
  press("Escape");
  expect(findReport()).toBeNull();
  expect(findList()).not.toBeNull();
  press("Escape");
  expect(findList()).toBeNull();
});

test("the Back and Close buttons step back too", () => {
  showing();
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(findReport()).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(findList()).toBeNull();
});

test("j and k scroll the report shown", () => {
  showing();
  const body = findReport()?.querySelector(".report-body") as HTMLElement;
  press("j");
  press("j");
  press("k");
  expect(body.scrollTop).toBe(16);
});

/** How many times the shown report Timings' markdown has rendered since the mock was cleared. */
function countReportRenders(): number {
  return vi.mocked(Markdown).mock.calls.filter(([props]) => props.text.startsWith("# Timings"))
    .length;
}

test("an unrelated event keeps the report's markdown, while a new note or report renders it", async () => {
  const socket = showing();
  vi.mocked(Markdown).mockClear();

  receive(socket, { type: "assistant_message", agent_id: "agent-4", turn_id: "u9", text: "hi" });
  expect(countReportRenders()).toBe(0);

  await act(async () => press("y"));
  expect(countReportRenders()).toBe(1);

  press("Escape");
  press("Enter");
  receive(socket, { ...SHOWN, body: "It took **4s**." });
  expect(countReportRenders()).toBe(2);
  expect(findReport()?.textContent).toContain("It took 4s.");
});

test("copying after an unrelated event still copies the report shown", async () => {
  const clipboard = fakeClipboard();
  const socket = showing(clipboard);
  receive(socket, { type: "assistant_message", agent_id: "agent-4", turn_id: "u9", text: "hi" });

  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Copy" })));

  expect(clipboard.written).toEqual(["# Timings\n\nIt took **3s**."]);
});

/** The right panel's sidebar, if it shows. */
function findSidebar(): HTMLElement | null {
  return screen.queryByRole("complementary", { name: "Sidebar" });
}

test("the reports page hides the sidebar, taking its width, and closing it shows it again", () => {
  const socket = viewing();
  expect(findSidebar()).not.toBeNull();

  press("k", true);
  receive(socket, { type: "reports_listed", reports: [TIMINGS] });
  expect(findSidebar()).toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("closed");

  press("Escape");
  expect(findList()).toBeNull();
  expect(findSidebar()).not.toBeNull();
});

/** The detail pane, if it's open. */
function findInspector(): HTMLElement | null {
  return screen.queryByRole("region", { name: /^Detail/ });
}

test("the reports page hides the open inspector and closing it shows the inspector again", () => {
  const socket = viewing();
  receive(socket, {
    type: "tool_call_started",
    agent_id: "agent-3",
    turn_id: "u1",
    call_id: "k1",
    name: "Read",
    arguments: { file_path: "a.py" },
  });
  press("Enter");
  press("Enter");
  expect(findInspector()).not.toBeNull();

  press("k", true);
  receive(socket, { type: "reports_listed", reports: [TIMINGS] });
  expect(findInspector()).toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("closed");

  press("Escape");
  expect(findList()).toBeNull();
  expect(findInspector()).not.toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("open");
});

test("a sidebar ctrl+b hid before the reports opened stays hidden once they close", () => {
  viewing();
  fireEvent.keyDown(document.body, { key: "b", ctrlKey: true, code: "KeyB" });

  press("k", true);
  press("Escape");

  expect(findList()).toBeNull();
  expect(findSidebar()).toBeNull();
});
