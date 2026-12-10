/**
 * Running, stopping, resetting and releasing in the app: their keys, the top bar and the panel
 * header, the confirms.
 */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of s1 on w1, or of none for a `null` session. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

const HOLD = { set: "stress", commit: "abc", reason: "Stress failed" };

/**
 * The app over fake sockets, its commands sent as c1, c2 and on, viewing s1 on w1, whose Snapshot
 * says the lanes `busy` and the merges held, as `extra` says, and whose summary has `summary`.
 */
function viewing(extra: object = {}, summary: object = {}): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  let count = 0;
  const newId = () => {
    count += 1;
    return `c${count}`;
  };
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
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
          sessions: [{ id: "s1", name: "today", active: true, ...summary }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return socket;
}

/** Press `letter` held with `ctrl`, or with `alt` if `held` says so, on `target`. */
function hold(letter: string, held: "ctrl" | "alt" = "ctrl", target: Element = document.body) {
  const init = held === "ctrl" ? { ctrlKey: true } : { altKey: true };
  act(() => {
    fireEvent.keyDown(target, { key: letter, code: `Key${letter.toUpperCase()}`, ...init });
  });
}

/** Press the plain key `key` on what has focus. */
function press(key: string): void {
  act(() => {
    fireEvent.keyDown(document.activeElement ?? document.body, { key });
  });
}

/** The commands sent on `socket` but those getting onto the session: Hello, Watch and Attach. */
function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((command) => !["hello", "watch", "attach"].includes(command.type));
}

/** The top bar's button `name`. */
function button(name: string): HTMLButtonElement {
  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  return within(toolbar).getByRole("button", { name }) as HTMLButtonElement;
}

/** The labels of the items of the top bar's `⋯` menu, opening it. */
function listMoreItems(): string[] {
  fireEvent.click(button("More actions"));
  return within(screen.getByRole("menu", { name: "More actions" }))
    .getAllByRole("menuitem")
    .map((item) => item.firstChild?.textContent ?? "");
}

/** The `⋯` menu's item `name`, opening the menu. */
function findMoreItem(name: string): HTMLButtonElement {
  fireEvent.click(button("More actions"));
  const menu = screen.getByRole("menu", { name: "More actions" });
  return within(menu).getByRole("menuitem", { name }) as HTMLButtonElement;
}

/** The panel header's Run button. */
function runButton(): HTMLButtonElement {
  const sidebar = screen.getByRole("complementary", { name: "Sidebar" });
  return within(sidebar).getByRole("button", { name: "Run tasks" }) as HTMLButtonElement;
}

test("ctrl+r runs the tasks and ctrl+s stops the work lane", () => {
  const socket = viewing();

  hold("r");
  hold("s");

  expect(sent(socket)).toEqual([{ type: "run_tasks" }, { type: "cancel_turn", lane: "work" }]);
});

test("ctrl+x on the architect's tab stops its lane, on the coder's the planner's", () => {
  const socket = viewing();

  fireEvent.click(screen.getByRole("tab", { name: "architect" }));
  hold("x");
  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  hold("x");

  expect(sent(socket)).toEqual([
    { type: "cancel_turn", lane: "architect" },
    { type: "cancel_turn", lane: "planner" },
  ]);
});

test("alt+n then y resets the shown tab's role", () => {
  const socket = viewing();
  fireEvent.click(screen.getByRole("tab", { name: "architect" }));

  hold("n", "alt");
  const dialog = screen.getByRole("alertdialog", { name: "Reset the architect?" });
  expect(dialog.textContent).toContain("y reset · n/esc cancel");
  press("y");

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(sent(socket)).toEqual([{ type: "reset_conversation", agent: "architect" }]);
});

test("the reset's confirm is a dialog opening with cancel focused, reset its primary choice", () => {
  viewing();

  hold("n", "alt");
  const dialog = screen.getByRole("alertdialog", { name: "Reset the planner?" });
  const cancel = within(dialog).getByRole("button", { name: "cancel" });

  expect(dialog.classList.contains("dialog")).toBe(true);
  expect(document.activeElement).toBe(cancel);
  expect(cancel.className).toBe("btn");
  expect(within(dialog).getByRole("button", { name: "reset" }).className).toBe("btn btn-primary");
});

test.each(["n", "Escape", "Enter"])("alt+n then %s sends nothing", (key) => {
  const socket = viewing();

  hold("n", "alt");
  press(key);

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(sent(socket)).toEqual([]);
});

test("ctrl+f does nothing unless merges are held, and then confirms and releases", () => {
  const socket = viewing();
  hold("f");
  expect(screen.queryByRole("alertdialog")).toBeNull();

  receive(socket, {
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [HOLD],
  });
  hold("f");
  const dialog = screen.getByRole("alertdialog", { name: "Release the merge hold?" });
  expect(dialog.textContent).toContain("stress hasn't passed.");
  fireEvent.click(within(dialog).getByRole("button", { name: "release" }));

  expect(sent(socket)).toEqual([{ type: "release_hold" }]);
});

test("a refused RunTasks shows its reason in the conversation", () => {
  const socket = viewing();

  hold("r");
  const run = socket().commands().at(-1);
  receive(
    socket,
    { type: "command_refused", command_id: run?.command_id, code: "invalid", message: "No tasks" },
    null,
  );

  expect(run?.payload).toEqual({ type: "run_tasks" });
  expect(screen.getByRole("region", { name: /^Conversation/ }).textContent).toContain("No tasks");
});

/** The agent `id` coding task `task`, as a Snapshot lists it running. */
function makeCoder(id: string, task: string): object {
  return { agent_id: id, role: "coder", task_id: task };
}

test("the top bar shows the session's name, its run and its agents, and why merges are held", () => {
  const agents = [makeCoder("agent-3", "t8"), makeCoder("agent-4", "t10")];
  viewing({ merge_holds: [HOLD], agents }, { state: "running", activity: [{ kind: "task_run" }] });
  const top = screen.getByRole("banner");

  expect(within(top).getByRole("heading", { level: 1 }).textContent).toBe("today");
  const pill = within(top).getByRole("status", { name: "Run in progress · 2 agents" });
  expect(pill.textContent).toBe("2 agents");
  expect(pill.title).toBe("Run in progress · 2 agents");
  expect(top.querySelector(".pill.warn")?.textContent).toBe("Merges held: stress failed");
  expect(listMoreItems()).toEqual(["Stop turn", "Reset", "Release hold"]);
});

test("the running pill counts one agent in the singular", () => {
  viewing({ agents: [makeCoder("agent-3", "t8")] }, { state: "running", activity: [] });

  const pill = within(screen.getByRole("banner")).getByRole("status", {
    name: "Run in progress · 1 agent",
  });
  expect(pill.textContent).toBe("1 agent");
});

test("without a hold the top bar shows no amber pill, and the ⋯ menu no Release hold", () => {
  viewing();
  const top = screen.getByRole("banner");

  expect(top.querySelector(".pill.warn")).toBeNull();
  expect(top.querySelector(".pill.running")).toBeNull();
  expect(listMoreItems()).toEqual(["Stop turn", "Reset"]);
});

test("the top bar's and panel header's buttons send what their keys send", () => {
  const socket = viewing({ merge_holds: [HOLD] });

  fireEvent.click(runButton());
  fireEvent.click(button("Stop run"));
  fireEvent.click(findMoreItem("Stop turn"));
  expect(screen.queryByRole("menu", { name: "More actions" })).toBeNull();
  fireEvent.click(findMoreItem("Reset"));
  expect(screen.getByRole("alertdialog", { name: "Reset the planner?" })).toBeTruthy();
  press("y");
  fireEvent.click(findMoreItem("Release hold"));
  press("y");

  expect(sent(socket)).toEqual([
    { type: "run_tasks" },
    { type: "cancel_turn", lane: "work" },
    { type: "cancel_turn", lane: "planner" },
    { type: "reset_conversation", agent: "planner" },
    { type: "release_hold" },
  ]);
});

test("each button's title ends with its key, which only the menu items show as a badge", () => {
  viewing();
  const stopTurn = findMoreItem("Stop turn");
  const reset = within(screen.getByRole("menu", { name: "More actions" })).getByRole("menuitem", {
    name: "Reset",
  });
  const shown = [runButton(), button("Stop run"), stopTurn, reset, button("Toggle sidebar")].map(
    (each) => [each.title, each.querySelector("kbd")?.textContent],
  );

  expect(shown).toEqual([
    ["Run tasks (ctrl+r)", undefined],
    ["Stop run (ctrl+s)", undefined],
    ["Stop turn (ctrl+x)", "ctrl+x"],
    ["Reset conversation (alt+n)", "alt+n"],
    ["Toggle sidebar (ctrl+b)", undefined],
  ]);
});

test("the panel header's Run looks enabled while the run works, though a click does nothing", () => {
  const socket = viewing({ busy: { work: true } });

  fireEvent.click(runButton());

  expect(runButton().getAttribute("aria-disabled")).toBe("true");
  expect(runButton().disabled).toBe(false);
  expect(button("Stop run").disabled).toBe(false);
  expect(sent(socket)).toEqual([]);
});

test("under a confirm the buttons are disabled, and the ⋯ menu closes", () => {
  viewing();
  fireEvent.click(button("More actions"));

  hold("n", "alt");

  expect(screen.queryByRole("menu", { name: "More actions" })).toBeNull();
  expect(button("More actions").disabled).toBe(true);
  expect(button("Stop run").disabled).toBe(true);
  expect(runButton().getAttribute("aria-disabled")).toBe("true");
});

test("the top bar's Stop run shows its label", () => {
  viewing();

  expect(button("Stop run").textContent).toBe("Stop run");
});

test("the panel header's Run is enabled while it's offered", () => {
  viewing();

  expect(runButton().hasAttribute("aria-disabled")).toBe(false);
});

test("the sidebar toggle hides the sidebar as ctrl+b does, and shows it again", () => {
  viewing();

  fireEvent.click(button("Toggle sidebar"));
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
  expect(button("Toggle sidebar").getAttribute("aria-pressed")).toBe("false");
  fireEvent.click(button("Toggle sidebar"));

  expect(screen.getByRole("complementary", { name: "Sidebar" })).toBeTruthy();
  expect(button("Toggle sidebar").getAttribute("aria-pressed")).toBe("true");
});

test("while typing in the prompt, ctrl+r runs but ctrl+x is left to the box", () => {
  const socket = viewing();
  press("i");
  const box = screen.getByRole("textbox", { name: /^Prompt/ });

  hold("r", "ctrl", box);
  hold("x", "ctrl", box);

  expect(sent(socket)).toEqual([{ type: "run_tasks" }]);
});
