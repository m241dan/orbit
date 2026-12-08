/** The app's conversation, shown from each Snapshot's transcript and the session's live events. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { FakeClock, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

/** The fake clock of the app `serveApp` last rendered. */
let clock: FakeClock = new FakeClock();

/** The app over fake sockets, welcomed and served the workspace w1 with its session s1. */
function serveApp() {
  const fakes = fakeDeps();
  clock = fakes.clock;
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
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null, null);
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
          path: "/src/mine",
          sessions: [{ id: "s1", name: "today", active: true }],
        },
      ],
    },
    null,
    null,
  );
  return socket;
}

type Socket = () => ReturnType<typeof fakeDeps>["sockets"]["last"];

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on `workspace`. */
function receive(
  socket: Socket,
  payload: object,
  session: string | null = "s1",
  workspace: string | null = "w1",
): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace, payload }));
}

/** Have `socket` receive the Snapshot of s1 whose transcript holds `payloads`. */
function snapshot(socket: Socket, ...payloads: object[]): void {
  const transcript = payloads.map((payload, index) => ({
    seq: index + 1,
    session: "s1",
    workspace: "w1",
    payload,
  }));
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    tasks: [],
    steps: [],
    transcript,
  });
}

/** The app viewing s1, resumed from the session picker. */
function viewing() {
  const socket = serveApp();
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  return socket;
}

/** The conversation's entries. */
function entries(): HTMLElement[] {
  const conversation = screen.getByRole("region", { name: "Conversation — today" });
  return within(conversation).queryAllByRole("listitem");
}

const said = (text: string) => ({
  type: "assistant_message",
  agent_id: "agent-3",
  turn_id: "t1",
  text,
});

test("a snapshot's transcript shows the prompt, then the reply rendered as markdown", () => {
  const socket = viewing();

  snapshot(
    socket,
    { type: "message_sent", agent: "planner", command_id: "c1", text: "Write it up" },
    { ...said("# Title\n\n```ts\nconst x = 1;\n```"), agent_id: null },
  );

  const [prompt, reply] = entries();
  expect(prompt?.className).toBe("user-msg");
  expect(prompt?.textContent).toBe("Write it up");
  expect(within(reply as HTMLElement).getByRole("heading", { level: 1 }).textContent).toBe("Title");
  expect(reply?.querySelector("pre code.hljs .hljs-keyword")?.textContent).toBe("const");
});

test("a second snapshot replaces the entries", () => {
  const socket = viewing();
  snapshot(socket, said("first"));

  snapshot(socket, said("second"));

  expect(entries().map((entry) => entry.textContent)).toEqual(["agent-3second"]);
});

test("a live message is dim until its turn ends, which brightens only the final answer", () => {
  const socket = viewing();
  snapshot(socket);
  receive(socket, said("Looking"));
  receive(socket, {
    type: "tool_call_started",
    agent_id: "agent-3",
    turn_id: "t1",
    call_id: "k1",
    name: "Read",
    arguments: {},
  });
  receive(socket, said("Done"));
  expect(entries().map((entry) => entry.classList.contains("dim"))).toEqual([true, false, true]);

  receive(socket, {
    type: "turn_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    reason: "completed",
  });

  expect(entries().map((entry) => entry.classList.contains("dim"))).toEqual([
    true,
    false,
    false,
    false,
  ]);
});

test("events of another session or workspace, and those not shown, are ignored", () => {
  const socket = viewing();
  snapshot(socket, said("mine"));

  receive(socket, said("theirs"), "s2");
  receive(socket, said("elsewhere"), "s1", "w2");
  receive(socket, said("nobody's"), null);
  receive(socket, { type: "reasoning_message", agent_id: "agent-3", turn_id: "t1", text: "hm" });

  expect(entries().map((entry) => entry.textContent)).toEqual(["agent-3mine"]);
});

test("live events before any session is viewed are ignored", () => {
  const socket = serveApp();

  receive(socket, said("early"));

  expect(screen.queryByRole("region")).toBeNull();
});

test("an error shows as an error notice, and a task header as a card", () => {
  const socket = viewing();
  snapshot(socket);

  receive(socket, { type: "error_occurred", code: "internal", message: "Boom" });
  receive(socket, { type: "task_started", task_id: "t9" });

  const [error, header] = entries();
  expect(error?.className).toBe("notice error");
  expect(error?.textContent).toBe("Boom");
  expect(header?.className).toBe("task-card");
  expect(header?.textContent).toBe("Task t9");
});

test("a tool call spins while it runs, then its same entry says what it did", () => {
  const socket = viewing();
  snapshot(socket);
  const read = { turn_id: "t1", call_id: "k1" };
  receive(socket, {
    ...read,
    type: "tool_call_started",
    name: "Read",
    arguments: { file_path: "src/x.py" },
  });
  const [running] = entries();
  expect(running?.textContent).toBe("◜ Read src/x.py");
  expect(running?.querySelector(".spinner")).not.toBeNull();

  const lines = Array.from({ length: 12 }, (_, index) => `${index}`).join("\n");
  receive(socket, { ...read, type: "tool_call_finished", output: lines });

  expect(entries().map((entry) => entry.textContent)).toEqual(["→ Read src/x.py ✓ 12 lines"]);
  expect(entries()[0]?.querySelector(".spinner")).toBeNull();
});

test("output whose call isn't shown starts collapsed, as the TUI's tool output does", () => {
  const socket = viewing();
  snapshot(socket);

  receive(socket, {
    type: "tool_call_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    call_id: "k9",
    output: "first\nsecond\nthird",
  });

  const [output] = entries();
  expect(within(output as HTMLElement).getByRole("button", { expanded: false }).textContent).toBe(
    "agent-3: first (+2 lines)",
  );
  expect(output?.textContent).not.toContain("third");
});

test("a refusal nothing awaits shows in the conversation, as the TUI's does", () => {
  const socket = viewing();
  snapshot(socket);

  receive(
    socket,
    { type: "command_refused", command_id: "c99", code: "unknown", message: "No stream" },
    null,
    null,
  );

  const [refused] = entries();
  expect(refused?.className).toBe("notice error");
  expect(refused?.textContent).toBe("No stream");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a failed command shows its exit code in the error style", () => {
  const socket = viewing();
  snapshot(socket);
  const bash = { turn_id: "t1", call_id: "k1" };
  receive(socket, {
    ...bash,
    type: "tool_call_started",
    name: "Bash",
    arguments: { command: "false" },
  });

  receive(socket, { ...bash, type: "tool_call_finished", output: "Exit code 1", is_error: true });

  const [failed] = entries();
  expect(failed?.className).toBe("call call-error");
  expect(failed?.textContent).toBe("→ Bash false ✗ exit 1");
});

test("the working row shows who runs, its clocks moving, until the turn's rule ends it", () => {
  const socket = viewing();
  snapshot(socket);
  receive(socket, { type: "turn_started", agent_id: "agent-3", turn_id: "t1" });
  const row = () => screen.queryByRole("list", { name: "Working" });
  expect(row()?.textContent).toBe("agent-3 0:00");
  expect(screen.getByRole("img", { name: "running" }).closest(".working-row")).not.toBeNull();

  act(() => clock.advance(12_000));
  receive(socket, {
    type: "tool_call_started",
    agent_id: "agent-3",
    turn_id: "t1",
    call_id: "k1",
    name: "Bash",
    arguments: { command: "uv run pytest" },
  });
  act(() => clock.advance(3_000));
  expect(row()?.textContent).toBe("agent-3 Bash uv run pytest 0:03 · 0:15");

  receive(socket, {
    type: "turn_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    reason: "cancelled",
  });

  expect(row()).toBeNull();
  expect(entries().at(-1)?.textContent).toBe("agent-3 stopped · 15s");
  expect(entries().at(-2)?.textContent).toBe("agent-3: → Bash uv run pytest ⊘ no result");
});

test("the working row sums up agents past three", () => {
  const socket = viewing();
  snapshot(socket);

  for (const agent of ["agent-1", "agent-2", "agent-3", "agent-4"]) {
    receive(socket, { type: "turn_started", agent_id: agent, turn_id: "t1" });
  }

  const row = screen.getByRole("list", { name: "Working" });
  expect(
    within(row)
      .getAllByRole("listitem")
      .map((line) => line.textContent),
  ).toEqual(["agent-1 0:00", "agent-2 0:00", "agent-3 0:00", "+1 more"]);
});

/** Have `socket` receive the Snapshot of s1 holding one prompt of `lines` lines, `first` first. */
function prompted(socket: Socket, first: string, lines: number): void {
  const rest = Array.from({ length: lines - 1 }, (_, index) => `line ${index + 2}`);
  const text = [first, ...rest].join("\n");
  snapshot(socket, { type: "message_sent", agent: "planner", command_id: "c1", text });
}

test("a new snapshot shows its long prompt collapsed, though the one it replaced was expanded", () => {
  const socket = viewing();
  prompted(socket, "first", 20);
  fireEvent.click(screen.getByRole("button", { name: "first (+19 lines)" }));

  prompted(socket, "second", 30);

  expect(screen.getByRole("button", { name: /^second/, expanded: false }).textContent).toBe(
    "second (+29 lines)",
  );
});

test("a live event leaves an expanded prompt expanded", () => {
  const socket = viewing();
  prompted(socket, "first", 20);
  fireEvent.click(screen.getByRole("button", { name: "first (+19 lines)" }));

  receive(socket, said("Reading"));

  expect(screen.getByRole("button", { name: "Collapse", expanded: true })).toBeTruthy();
});

/** The conversation's list of entries, given the scroll sizes of one 1000 tall showing 100. */
function sizedList(): HTMLElement {
  const conversation = screen.getByRole("region", { name: "Conversation — today" });
  const list = within(conversation).getByRole("list", { name: "" });
  Object.defineProperty(list, "clientHeight", { configurable: true, value: 100 });
  Object.defineProperty(list, "scrollHeight", { configurable: true, value: 1000 });
  return list;
}

test("a new snapshot follows the latest output again, though the user had scrolled up", () => {
  const socket = viewing();
  snapshot(socket, said("first"));
  const scrolled = sizedList();
  scrolled.scrollTop = 200;
  fireEvent.scroll(scrolled);

  snapshot(socket, said("second"));
  const list = sizedList();
  receive(socket, said("more"));

  expect(list.scrollTop).toBe(1000);
});

test("a live event keeps the timeline where the user scrolled up to", () => {
  const socket = viewing();
  snapshot(socket, said("first"));
  const list = sizedList();
  list.scrollTop = 200;
  fireEvent.scroll(list);

  receive(socket, said("more"));

  expect(list.scrollTop).toBe(200);
});
