/** Running, stopping, resetting and releasing in the app: their keys, the toolbar, the confirms. */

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
 * says the lanes `busy` and the merges held, as `extra` says.
 */
function viewing(extra: object = {}): Socket {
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

/** The toolbar's button `name`. */
function button(name: string): HTMLButtonElement {
  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  return within(toolbar).getByRole("button", { name }) as HTMLButtonElement;
}

/** What the footer lists. */
function footer(): string[] {
  return within(screen.getByRole("list", { name: "Keys" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent ?? "");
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
  expect(footer()).toEqual(["y Confirm", "n Cancel"]);
  press("y");

  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(sent(socket)).toEqual([{ type: "reset_conversation", agent: "architect" }]);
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
  expect(footer()).not.toContain("ctrl+f Release merges");

  receive(socket, {
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [HOLD],
  });
  expect(footer()).toContain("ctrl+f Release merges");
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

test("the toolbar's buttons send the same commands, the key in each tooltip", () => {
  const socket = viewing({ merge_holds: [HOLD] });

  expect(button("Run").title).toBe("ctrl+r");
  for (const name of ["Run", "Stop run", "Stop turn"]) {
    fireEvent.click(button(name));
  }
  fireEvent.click(button("Reset"));
  press("y");
  fireEvent.click(button("Release hold"));
  press("y");

  expect(sent(socket)).toEqual([
    { type: "run_tasks" },
    { type: "cancel_turn", lane: "work" },
    { type: "cancel_turn", lane: "planner" },
    { type: "reset_conversation", agent: "planner" },
    { type: "release_hold" },
  ]);
});

test("the toolbar's Run and Release hold are disabled when their keys wouldn't act", () => {
  viewing({ busy: { work: true } });

  expect(button("Run").disabled).toBe(true);
  expect(button("Release hold").disabled).toBe(true);
  expect(button("Stop run").disabled).toBe(false);
});

test("the footer lists the actions as the TUI's does", () => {
  viewing();

  expect(footer()).toEqual(
    expect.arrayContaining([
      "ctrl+r Run tasks",
      "ctrl+s Stop run",
      "ctrl+x Stop turn",
      "alt+n Reset conversation",
    ]),
  );
});

test("while typing in the prompt, ctrl+r runs but ctrl+x is left to the box", () => {
  const socket = viewing();
  press("i");
  const box = screen.getByRole("textbox", { name: /^Prompt/ });

  hold("r", "ctrl", box);
  hold("x", "ctrl", box);

  expect(sent(socket)).toEqual([{ type: "run_tasks" }]);
});
