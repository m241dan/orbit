/** The agents pane in the app: its rows, reaching it by key, cancelling an agent and its refusal. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { pickRoleHue } from "../view/roles";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 1000;

/** Have `socket` receive `payload`, an event of s1 on w1, or of the control plane for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

const TWO_AGENTS = [
  { agent_id: "agent-1", role: "coder", task_id: "7" },
  {
    agent_id: "agent-2",
    role: "reviewer",
    task_id: "8",
    open_requests: [{ request_id: "r", tool: "complete_task" }],
    spent: { cost_usd: 0.4 },
  },
];

/**
 * The app over fake sockets, its commands sent as c1, c2 and on, viewing s1 on w1, whose Snapshot
 * says `agents` run.
 */
function viewing(agents: readonly object[] = TWO_AGENTS): Socket {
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
        { id: "w1", label: "mine", sessions: [{ id: "s1", name: "today", active: true }] },
      ],
    },
    null,
  );
  press("Enter");
  press("Enter");
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents,
    busy: {},
    tasks: [],
    steps: [],
  });
  return socket;
}

/** Press each of `keys` on what has focus. */
function press(...keys: string[]): void {
  for (const key of keys) {
    act(() => {
      fireEvent.keyDown(document.activeElement ?? document.body, { key });
    });
  }
}

/** Press ctrl+b, which hides the sidebar or shows it again. */
function hideOrShowSidebar(): void {
  act(() => {
    fireEvent.keyDown(document.body, { key: "b", code: "KeyB", ctrlKey: true });
  });
}

/** The agents pane. */
function pane(): HTMLElement {
  return screen.getByRole("region", { name: "Agents" });
}

/** The verification steps' panel. */
function findSteps(): HTMLElement {
  return screen.getByRole("region", { name: "Verification steps" });
}

/** The lines of the agents pane's rows: each agent's id, what it's doing and its cost, if any. */
function lines(): string[] {
  return within(pane())
    .getAllByRole("listitem")
    .map((item) => {
      const parts = [".agent-id", ".what", ".cost"].map(
        (part) => item.querySelector(part)?.textContent ?? "",
      );
      return parts[0] === "" ? (item.textContent ?? "") : describeParts(parts);
    });
}

/** A row's `parts` as a line: its id, then what it's doing and its cost, if any, after dots. */
function describeParts([id, ...rest]: string[]): string {
  return `${id} ${rest.filter(Boolean).join(" · ")}`;
}

/** The commands sent on `socket` but those getting onto the session: Hello, Watch and Attach. */
function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((command) => !["hello", "watch", "attach"].includes(command.type));
}

/** What the footer lists. */
function footer(): string[] {
  return within(screen.getByRole("list", { name: "Keys" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

test("a Snapshot's running agents are listed, and AgentExited removes one", () => {
  const socket = viewing();

  expect(lines()).toEqual([
    "agent-1 coder · task 7 · working",
    "agent-2 reviewer · task 8 · waiting on complete_task · $0.40",
  ]);
  receive(socket, { type: "agent_exited", agent_id: "agent-1", reason: "finished" });
  expect(lines()).toEqual(["agent-2 reviewer · task 8 · waiting on complete_task · $0.40"]);
  receive(socket, { type: "agent_exited", agent_id: "agent-2", reason: "killed" });
  expect(lines()).toEqual(["No agents running"]);
});

test("agents starting, calling orbit and finishing turns keep the rows current", () => {
  const socket = viewing([]);

  receive(socket, { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "9" });
  receive(socket, {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "q",
    tool: "get_task",
    arguments: {},
  });
  expect(lines()).toEqual(["agent-3 coder · task 9 · waiting on get_task"]);
  receive(socket, { type: "agent_reply", agent_id: "agent-3", request_id: "q", text: "ok" });
  receive(socket, {
    type: "turn_finished",
    turn_id: "t",
    reason: "completed",
    agent_id: "agent-3",
    usage: { cost_usd: 0.25 },
  });
  expect(lines()).toEqual(["agent-3 coder · task 9 · working · $0.25"]);
});

test("each agent's avatar shows its role's initial in its role's hue", () => {
  viewing();

  const avatars = [...pane().querySelectorAll<HTMLElement>(".avatar")];
  expect(avatars.map((avatar) => avatar.textContent)).toEqual(["C", "R"]);
  expect(avatars[0]?.style.background).toBe(`var(--role-${pickRoleHue("coder")})`);
  expect(avatars[1]?.style.background).toBe(`var(--role-${pickRoleHue("reviewer")})`);
});

test("another session's agent events leave the pane as it is", () => {
  const socket = viewing([]);

  receive(
    socket,
    { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "9" },
    "s2",
  );
  expect(lines()).toEqual(["No agents running"]);
});

test("h, j, k and l reach the pane in the TUI's order, past the verification steps", () => {
  viewing();

  press("l", "j");
  expect(findSteps().className).toBe("card verification selected");
  press("j");
  expect(pane().className).toBe("card agents selected");
  expect(findSteps().className).toBe("card verification");
  press("k");
  expect(pane().className).toBe("card agents");
  expect(findSteps().className).toBe("card verification selected");
  press("k");
  expect(document.querySelector(".task-list.selected")).not.toBeNull();
  press("j", "j", "h");
  expect(pane().className).toBe("card agents");
  expect(document.querySelector(".composer.selected")).not.toBeNull();
});

test("l from the prompt selects the verification steps, whose h goes back to it", () => {
  viewing();

  press("i", "Escape", "l");
  expect(findSteps().className).toBe("card verification selected");
  expect(document.querySelector(".composer.selected")).toBeNull();
  expect(footer()).not.toContain("enter Activate");
  press("Enter", "Escape");
  expect(findSteps().className).toBe("card verification selected");
  press("h");
  expect(document.querySelector(".composer.selected")).not.toBeNull();
});

test("clicking the verification steps selects them, and ctrl+b skips and leaves them", () => {
  viewing();

  fireEvent.click(within(findSteps()).getByRole("heading", { name: "Verification steps" }));
  expect(findSteps().className).toBe("card verification selected");
  hideOrShowSidebar();
  expect(screen.queryByRole("region", { name: "Verification steps" })).toBeNull();
  expect(document.querySelector(".conversation.selected")).not.toBeNull();
  press("j", "l");
  expect(document.querySelector(".composer.selected")).not.toBeNull();
  hideOrShowSidebar();
  press("l");
  expect(findSteps().className).toBe("card verification selected");
});

test("enter, j, c sends CancelAgent for the second agent, and a refusal shows its reason", () => {
  const socket = viewing();

  press("l", "j", "j", "enter");
  expect(pane().className).toBe("card agents active");
  expect(footer()).toEqual(expect.arrayContaining(["c Cancel agent", "esc Leave"]));
  press("j");
  const second = within(pane()).getAllByRole("listitem")[1] as HTMLElement;
  expect(second.getAttribute("aria-current")).toBe("true");
  press("c");
  expect(sent(socket)).toEqual([{ type: "cancel_agent", agent_id: "agent-2" }]);

  const cancel = socket().commands().at(-1);
  receive(
    socket,
    {
      type: "command_refused",
      command_id: cancel?.command_id,
      code: "invalid",
      message: "agent-2 isn't running",
    },
    null,
  );
  expect(screen.getByRole("region", { name: /^Conversation/ }).textContent).toContain(
    "agent-2 isn't running",
  );
  press("Escape");
  expect(pane().className).toBe("card agents selected");
  expect(footer()).toEqual(expect.arrayContaining(["enter Activate"]));
});

test("a row's cancel button sends CancelAgent as c does, and clicking a row highlights it", () => {
  const socket = viewing();

  const cancel = within(pane()).getByRole("button", { name: "Cancel agent-1" });
  expect(cancel.getAttribute("title")).toBe("Cancel (c)");
  fireEvent.click(cancel);
  expect(sent(socket)).toEqual([{ type: "cancel_agent", agent_id: "agent-1" }]);
  expect(pane().className).toBe("card agents");

  fireEvent.click(within(pane()).getByText("agent-2"));
  expect(pane().className).toBe("card agents active");
  const second = within(pane()).getAllByRole("listitem")[1] as HTMLElement;
  expect(second.getAttribute("aria-current")).toBe("true");
});

test("clicking the pane outside its rows selects it, and ctrl+b leaves it", () => {
  viewing();

  fireEvent.click(within(pane()).getByRole("heading", { name: "Agents" }));
  expect(pane().className).toBe("card agents selected");
  hideOrShowSidebar();
  expect(screen.queryByRole("region", { name: "Agents" })).toBeNull();
  expect(document.querySelector(".conversation.selected")).not.toBeNull();
});

test("clicking the task list leaves the active pane, so j, j reselects it inactive", () => {
  viewing();

  press("l", "j", "j", "enter");
  fireEvent.click(screen.getByRole("heading", { name: /^Task list/ }));
  press("j", "j");
  expect(pane().className).toBe("card agents selected");
  expect(footer()).toEqual(expect.arrayContaining(["enter Activate"]));
  expect(footer()).not.toContain("c Cancel agent");
});

test("hiding the sidebar leaves the active pane, so it comes back inactive", () => {
  viewing();

  press("l", "j", "j", "enter");
  hideOrShowSidebar();
  hideOrShowSidebar();
  fireEvent.click(within(pane()).getByRole("heading", { name: "Agents" }));
  expect(pane().className).toBe("card agents selected");
  expect(footer()).toEqual(expect.arrayContaining(["enter Activate"]));
  expect(footer()).not.toContain("c Cancel agent");
});
