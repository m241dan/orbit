/** Consultations and agents' calls held for approval in the app: asked about, decided and closed. */

import { act, fireEvent, render, screen } from "@testing-library/react";
import type { CommandEnvelope } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { APPROVAL_TITLE, TOOL_CALL_TITLE } from "../view/approvals";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** The app over fake sockets, viewing s1 on w1, its Snapshot with `extra`. */
function viewing(extra: object = {}): Socket {
  const fakes = fakeDeps();
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const workspaces = [
    {
      id: "w1",
      label: "mine",
      sessions: [{ id: "s1", name: "today", active: true }],
      agents: WORKSPACE_ROLES,
    },
  ];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return socket;
}

const CONSULTATION = {
  type: "approval_requested",
  consultation: 1,
  asker: "planner",
  consultant: "experimenter",
  title: "Check X",
  asked: 6,
};

/** The agent's call `call` to `create_issue`, held. */
function holdCall(call: number) {
  return {
    type: "tool_call_held",
    call,
    agent_id: "agent-1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: { title: "Flaky test" },
  };
}

/** Press `key` on the page. */
function press(key: string): void {
  fireEvent.keyDown(document.body, { key });
}

/** The modal titled `title`, if it shows. */
function findModal(title: string): HTMLElement | null {
  return screen.queryByRole("alertdialog", { name: title });
}

/** The decisions the app sent on `socket`. */
function listDecisions(socket: Socket): CommandEnvelope["payload"][] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((payload) => payload.type === "decide_approval" || payload.type === "decide_tool_call");
}

test("a consultation held is asked about in the TUI's words, and a allows it", () => {
  const socket = viewing();
  receive(socket, CONSULTATION);

  const shown = findModal(APPROVAL_TITLE);
  expect(shown?.textContent).toContain(
    "The planner wants to ask the experimenter: 'Check X'. It has asked 6 times this hour.",
  );
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(
    expect.arrayContaining(["a Allow", "h Allow for the rest of the hour", "d Deny"]),
  );
  press("a");

  expect(listDecisions(socket)).toEqual([
    { type: "decide_approval", consultation: 1, decision: "allow" },
  ]);
  expect(findModal(APPROVAL_TITLE)).toBeNull();
});

test("h allows a consultation for the rest of the hour, and esc doesn't answer", () => {
  const socket = viewing();
  receive(socket, CONSULTATION);
  press("Escape");
  expect(findModal(APPROVAL_TITLE)).not.toBeNull();

  press("h");

  expect(listDecisions(socket)).toEqual([
    { type: "decide_approval", consultation: 1, decision: "allow_hour" },
  ]);
});

test("a call held while typing in the prompt takes the focus, so its a allows it", () => {
  const socket = viewing();
  press("i");
  const box = screen.getByRole("textbox", { name: /^Prompt/ }) as HTMLTextAreaElement;
  fireEvent.change(box, { target: { value: "half a thought" } });
  expect(document.activeElement).toBe(box);

  receive(socket, holdCall(1));

  const focused = document.activeElement;
  expect(focused).toBe(findModal(TOOL_CALL_TITLE));
  expect(focused?.getAttribute("role")).toBe("alertdialog");
  fireEvent.keyDown(focused ?? document.body, { key: "a" });
  expect(listDecisions(socket)).toEqual([{ type: "decide_tool_call", call: 1, decision: "allow" }]);
  expect(box.value).toBe("half a thought");
});

test("another frontend's decision on a consultation closes it", () => {
  const socket = viewing();
  receive(socket, CONSULTATION);

  receive(socket, { type: "approval_decided", consultation: 1, decision: "deny" });

  expect(findModal(APPROVAL_TITLE)).toBeNull();
  expect(listDecisions(socket)).toEqual([]);
});

test("a call held for create_issue is asked about, and its Deny button denies it", () => {
  const socket = viewing();
  receive(socket, holdCall(1));

  expect(findModal(TOOL_CALL_TITLE)?.textContent).toContain(
    'The coder wants to call github__create_issue with {"title": "Flaky test"}.',
  );
  expect(screen.queryByRole("button", { name: /Allow for the rest/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "d Deny" }));

  expect(listDecisions(socket)).toEqual([{ type: "decide_tool_call", call: 1, decision: "deny" }]);
  expect(findModal(TOOL_CALL_TITLE)).toBeNull();
});

test("a call's h does nothing, as it offers no such choice", () => {
  const socket = viewing();
  receive(socket, holdCall(1));

  press("h");

  expect(listDecisions(socket)).toEqual([]);
  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
});

test("ToolCallDecided closes the call asked about", () => {
  const socket = viewing();
  receive(socket, holdCall(1));

  receive(socket, { type: "tool_call_decided", call: 1, decision: "allowed" });

  expect(findModal(TOOL_CALL_TITLE)).toBeNull();
});

test("an expiry closes the call asked about, saying nothing more, as the TUI does", () => {
  const socket = viewing();
  receive(socket, holdCall(1));

  receive(socket, { type: "tool_call_decided", call: 1, decision: "expired" });

  expect(findModal(TOOL_CALL_TITLE)).toBeNull();
  expect(screen.queryByText(/expired/)).toBeNull();
});

test("a refusal of a decision, made first elsewhere, says nothing, even under the picker", () => {
  const socket = viewing();
  receive(socket, holdCall(1));
  press("a");
  fireEvent.keyDown(document.body, { key: "∑", code: "KeyW", altKey: true });
  expect(screen.getByRole("dialog", { name: "Workspaces" })).not.toBeNull();
  const sent = socket()
    .commands()
    .find((envelope) => envelope.payload.type === "decide_tool_call");

  receive(
    socket,
    {
      type: "command_refused",
      command_id: sent?.command_id,
      code: "unknown",
      message: "No call 1.",
    },
    null,
  );

  expect(screen.queryByText(/No call 1/)).toBeNull();
});

test("two held at once are asked about in turn, the second once the first is decided", () => {
  const socket = viewing();
  receive(socket, holdCall(1));
  receive(socket, CONSULTATION);
  receive(socket, holdCall(1));
  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
  expect(findModal(APPROVAL_TITLE)).toBeNull();

  press("a");

  expect(findModal(APPROVAL_TITLE)).not.toBeNull();
  press("d");
  expect(listDecisions(socket)).toEqual([
    { type: "decide_tool_call", call: 1, decision: "allow" },
    { type: "decide_approval", consultation: 1, decision: "deny" },
  ]);
  expect(findModal(APPROVAL_TITLE)).toBeNull();
});

test("a decision on one waiting drops it, leaving the one asked about", () => {
  const socket = viewing();
  receive(socket, holdCall(1));
  receive(socket, holdCall(2));

  receive(socket, { type: "tool_call_decided", call: 2, decision: "withdrawn" });
  press("a");

  expect(findModal(TOOL_CALL_TITLE)).toBeNull();
});

test("a Snapshot with one held call asks about it", () => {
  const socket = viewing({ tool_calls: [holdCall(3)], approvals: [] });

  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
  press("a");
  expect(listDecisions(socket)).toEqual([{ type: "decide_tool_call", call: 3, decision: "allow" }]);
});

test("a Snapshot keeps the call asked about shown, then asks the consultation it holds", () => {
  const socket = viewing();
  receive(socket, holdCall(1));

  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    approvals: [CONSULTATION],
    tool_calls: [holdCall(1)],
  });

  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
  press("a");
  expect(findModal(APPROVAL_TITLE)).not.toBeNull();
  press("d");
  expect(listDecisions(socket)).toEqual([
    { type: "decide_tool_call", call: 1, decision: "allow" },
    { type: "decide_approval", consultation: 1, decision: "deny" },
  ]);
});

test("a Snapshot holding a consultation and a call asks the consultation first", () => {
  const socket = viewing({ approvals: [CONSULTATION], tool_calls: [holdCall(2)] });

  expect(findModal(APPROVAL_TITLE)).not.toBeNull();
  expect(findModal(TOOL_CALL_TITLE)).toBeNull();
  press("a");
  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
  expect(listDecisions(socket)).toEqual([
    { type: "decide_approval", consultation: 1, decision: "allow" },
  ]);
});

test("a Snapshot holding nothing closes the one asked about", () => {
  const socket = viewing();
  receive(socket, CONSULTATION);

  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });

  expect(findModal(APPROVAL_TITLE)).toBeNull();
});

test("another session's requests and decisions are left alone", () => {
  const socket = viewing();
  receive(socket, holdCall(1), "s2");
  expect(findModal(TOOL_CALL_TITLE)).toBeNull();

  receive(socket, holdCall(1));
  receive(socket, { type: "tool_call_decided", call: 1, decision: "allowed" }, "s2");
  receive(socket, { type: "approval_decided", consultation: 1, decision: "deny" }, "s2");
  expect(findModal(TOOL_CALL_TITLE)).not.toBeNull();
});

test.each([
  ["a consultation", APPROVAL_TITLE, CONSULTATION],
  ["a call", TOOL_CALL_TITLE, holdCall(1)],
])(
  "%s held is dropped once its workspace is gone, and the picker's keys work",
  (_, title, held) => {
    const socket = viewing();
    receive(socket, held);
    const workspaces = [
      {
        id: "w2",
        label: "yours",
        sessions: [{ id: "s2", name: "later", active: true }],
        agents: WORKSPACE_ROLES,
      },
    ];

    receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);

    expect(findModal(title)).toBeNull();
    expect(screen.getByRole("dialog", { name: "Workspaces" })).not.toBeNull();
    press("Enter");
    press("Enter");
    const attaches = socket()
      .commands()
      .map((envelope) => envelope.payload)
      .filter((payload) => payload.type === "attach");
    expect(attaches.at(-1)).toEqual({ type: "attach", workspace: "w2", session: "s2" });
  },
);

test.each([
  ["a consultation", APPROVAL_TITLE, CONSULTATION, { type: "decide_approval", consultation: 1 }],
  ["a call", TOOL_CALL_TITLE, holdCall(1), { type: "decide_tool_call", call: 1 }],
])(
  "%s held stays asked about through a Catalog still listing its session",
  (_, title, held, decided) => {
    const socket = viewing();
    receive(socket, held);
    const workspaces = [
      {
        id: "w1",
        label: "mine",
        sessions: [{ id: "s1", name: "renamed", active: true }],
        agents: WORKSPACE_ROLES,
      },
      {
        id: "w2",
        label: "yours",
        sessions: [{ id: "s2", name: "later", active: true }],
        agents: WORKSPACE_ROLES,
      },
    ];

    receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);

    expect(findModal(title)).not.toBeNull();
    press("a");
    expect(listDecisions(socket)).toEqual([{ ...decided, decision: "allow" }]);
  },
);
