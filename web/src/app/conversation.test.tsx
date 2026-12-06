/** The app's conversation, shown from each Snapshot's transcript and the session's live events. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

/** The app over fake sockets, welcomed and served the workspace w1 with its session s1. */
function served() {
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
  const socket = served();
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
  expect(prompt?.textContent).toBe("❯Write it up");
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
  expect(entries().map((entry) => entry.classList.contains("thinking"))).toEqual([
    true,
    false,
    true,
  ]);

  receive(socket, {
    type: "turn_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    reason: "completed",
  });

  expect(entries().map((entry) => entry.classList.contains("thinking"))).toEqual([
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
  const socket = served();

  receive(socket, said("early"));

  expect(screen.queryByRole("region")).toBeNull();
});

test("an error shows in the error style, and a task header in the accent style", () => {
  const socket = viewing();
  snapshot(socket);

  receive(socket, { type: "error_occurred", code: "internal", message: "Boom" });
  receive(socket, { type: "task_started", task_id: "t9" });

  const [error, header] = entries();
  expect(error?.className).toBe("entry entry-error");
  expect(error?.textContent).toBe("Boom");
  expect(header?.className).toBe("entry entry-user");
  expect(header?.textContent).toBe("Task t9");
});
