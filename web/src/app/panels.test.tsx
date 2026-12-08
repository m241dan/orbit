/** The sidebar's panels in the app: the verification steps, and the review line under the agents. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { NO_STEPS_NOTE } from "../view/panels";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** The app over fake sockets and a fake clock, viewing s1 on w1, its Snapshot with `extra`. */
function viewing(extra: object = {}): { socket: Socket; clock: FakeClock } {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  receive(
    socket,
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return { socket, clock: fakes.clock };
}

/** The panel titled `name`. */
function panel(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

/** The lines the panel titled `name` lists, each after the name of its status icon. */
function lines(name: string): string[] {
  return within(panel(name))
    .getAllByRole("listitem")
    .map(
      (item) => `${within(item).getByRole("img").getAttribute("aria-label")} ${item.textContent}`,
    );
}

const STEPS = [
  { name: "Lint", status: "passed" },
  { name: "Unit tests", status: "running" },
  { name: "Docs", status: "failed" },
];

test("the steps show with their status icons, the running one with how long it has run", () => {
  const { socket, clock } = viewing();

  receive(socket, { type: "verification_changed", steps: STEPS });

  expect(lines("Verification steps")).toEqual([
    "done Lint",
    "running Unit tests 0s",
    "failed Docs",
  ]);
  act(() => clock.advance(12_000));
  expect(lines("Verification steps")[1]).toBe("running Unit tests 12s");
});

/** How many of `clock`'s pending calls wait a second, the panel's tick among them. */
function countSecondWaits(clock: FakeClock): number {
  return clock.pendingDelays().filter((delay) => delay === 1000).length;
}

test("the steps stop ticking once none runs", () => {
  const { socket, clock } = viewing();
  const baseline = countSecondWaits(clock);

  receive(socket, { type: "verification_changed", steps: STEPS });
  const running = countSecondWaits(clock);
  receive(socket, { type: "verification_changed", steps: [{ name: "Lint", status: "passed" }] });
  act(() => clock.advance(5_000));

  expect(running).toBe(baseline + 1);
  expect(countSecondWaits(clock)).toBe(baseline);
  expect(lines("Verification steps")).toEqual(["done Lint"]);
});

test("a set's run shows its title and, failed, the last lines of its output", () => {
  const { socket } = viewing();
  const output = Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n");

  receive(socket, {
    type: "verification_changed",
    steps: [{ name: "Mutation", status: "failed" }],
    title: "mutation",
    output,
  });

  const shown = panel("Verification steps");
  expect(within(shown).getByText("mutation")).toBeTruthy();
  expect(lines("Verification steps")).toEqual(["failed Mutation"]);
  expect(shown.querySelector("pre.output > code")?.textContent).toBe(
    Array.from({ length: 10 }, (_, index) => `line ${index + 3}`).join("\n"),
  );
});

test("the snapshot's steps show under their title", () => {
  viewing({ steps: [{ name: "Lint", status: "pending" }], steps_title: "Startup check" });

  expect(within(panel("Verification steps")).getByText("Startup check")).toBeTruthy();
  expect(lines("Verification steps")).toEqual(["pending Lint"]);
});

test("with no steps configured, the verification panel says so", () => {
  viewing({ steps: [] });

  expect(within(panel("Verification steps")).getByText(NO_STEPS_NOTE)).toBeTruthy();
});

test("a ReviewStatus shows as the agents pane's subtitle, as the TUI's review line does", () => {
  const { socket } = viewing();
  const agents = panel("Agents");
  expect(agents.querySelector(".pane-subtitle")).toBeNull();
  expect(screen.queryByRole("region", { name: "Review" })).toBeNull();

  receive(socket, { type: "review_status", paused: false, open_batches: 2 });
  expect(agents.querySelector(".pane-subtitle")?.textContent).toBe("review: active · 2 open");
  receive(socket, { type: "review_status", paused: true, open_batches: 2 });
  expect(agents.querySelector(".pane-subtitle")?.textContent).toBe("review: paused");
});

test("merge holds have no panel of their own; the task list's title names them", () => {
  const { socket } = viewing();

  receive(socket, {
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
    waiting_to_merge: ["3"],
  });

  expect(screen.queryByRole("region", { name: "Merge holds" })).toBeNull();
  expect(
    screen.getByRole("heading", { name: "Task list · merges held: stress failed" }),
  ).toBeTruthy();
});

/** The names of the sidebar's regions, in order. */
function listRegions(): string[] {
  const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
  return within(sidebar)
    .getAllByRole("region")
    .map(
      (region) =>
        region.getAttribute("aria-label") ?? region.querySelector("h2")?.textContent ?? "",
    );
}

/** Pick the panel header's view `label`. */
function pickView(label: string): void {
  const head = document.querySelector(".panel-head") as HTMLElement;
  fireEvent.click(within(head).getByRole("button", { name: label }));
}

test("the Tasks view lists the task list first, the Run view the verification steps", () => {
  viewing();
  expect(listRegions().slice(0, 2)).toEqual(["Task list", "Verification steps"]);

  pickView("Run");

  expect(listRegions().slice(0, 2)).toEqual(["Verification steps", "Task list"]);
  expect(
    within(document.querySelector(".panel-head") as HTMLElement)
      .getByRole("button", { name: "Run" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  pickView("Tasks");
  expect(listRegions()[0]).toBe("Task list");
});

test("the Run view survives a new Snapshot", () => {
  const { socket } = viewing();
  pickView("Run");

  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });

  expect(listRegions().slice(0, 2)).toEqual(["Verification steps", "Task list"]);
});
