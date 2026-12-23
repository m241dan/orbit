import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { pickRoleHue } from "../view/roles";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 1000;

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

function press(...keys: string[]): void {
  for (const key of keys) {
    act(() => {
      fireEvent.keyDown(document.activeElement ?? document.body, { key });
    });
  }
}

function hideOrShowSidebar(): void {
  act(() => {
    fireEvent.keyDown(document.body, { key: "b", code: "KeyB", ctrlKey: true });
  });
}

function pane(): HTMLElement {
  return screen.getByRole("region", { name: "Agents" });
}

function selectPane(): void {
  fireEvent.click(within(pane()).getByRole("heading", { name: "Agents" }));
}

function findHighlighted(): string[] {
  return [...pane().querySelectorAll('[aria-current="true"]')].map(
    (row) => row.getAttribute("data-agent") ?? "",
  );
}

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

function describeParts([id, ...rest]: string[]): string {
  return `${id} ${rest.filter(Boolean).join(" · ")}`;
}

function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((command) => !["hello", "watch", "attach"].includes(command.type));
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

test("enter, j, c sends CancelAgent for the second agent, and a refusal shows its reason", () => {
  const socket = viewing();

  selectPane();
  press("enter", "j");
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
  expect(findHighlighted()).toEqual([]);
});

test("a row's cancel button sends CancelAgent as c does, and clicking a row highlights it", () => {
  const socket = viewing();

  const cancel = within(pane()).getByRole("button", { name: "Cancel agent-1" });
  expect(cancel.getAttribute("title")).toBe("Cancel (c)");
  fireEvent.click(cancel);
  expect(sent(socket)).toEqual([{ type: "cancel_agent", agent_id: "agent-1" }]);
  expect(findHighlighted()).toEqual([]);

  fireEvent.click(within(pane()).getByText("agent-2"));
  const second = within(pane()).getAllByRole("listitem")[1] as HTMLElement;
  expect(second.getAttribute("aria-current")).toBe("true");
});

test("clicking the pane outside its rows selects it, so enter activates it on its first row", () => {
  viewing();

  selectPane();
  press("enter");

  expect(findHighlighted()).toEqual(["agent-1"]);
});

test("clicking the task list leaves the active pane, so a click comes back to it inactive", () => {
  viewing();

  selectPane();
  press("enter");
  fireEvent.click(screen.getByRole("heading", { name: "Work" }));
  selectPane();

  expect(findHighlighted()).toEqual([]);
});

test("hiding the sidebar leaves the active pane, so it comes back inactive", () => {
  viewing();

  selectPane();
  press("enter");
  hideOrShowSidebar();
  hideOrShowSidebar();
  selectPane();

  expect(findHighlighted()).toEqual([]);
});

test("hiding the sidebar leaves the selected pane, so enter doesn't activate it once shown", () => {
  viewing();

  selectPane();
  hideOrShowSidebar();
  expect(screen.queryByRole("region", { name: "Agents" })).toBeNull();
  hideOrShowSidebar();
  press("enter");

  expect(findHighlighted()).toEqual([]);
});
