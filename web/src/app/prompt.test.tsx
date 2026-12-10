/** The app's prompt, shortcut sheet and window keys: typing, sending, moving between windows. */

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { role, WORKSPACE_ROLES } from "../testing/tabs";
import { findCollapse } from "../view/browsing";
import { App } from "./App";
import { startLink } from "./connect";

// The browsing view as it is, its collapse wrapped in a spy so tests can count the entries the
// conversation's timeline lays out.
vi.mock("../view/browsing", async (importActual) => {
  const actual = await importActual<typeof import("../view/browsing")>();
  return { ...actual, findCollapse: vi.fn(actual.findCollapse) };
});

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of s1 on w1, or of none for a `null` session. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** What a workspace w1 serving s1, `active` or not, with `roles`, read-only if `readOnly`, says. */
interface Served {
  readonly roles?: readonly object[];
  readonly active?: boolean;
  readonly readOnly?: boolean;
}

/** The Catalog serving w1 as `served` says. */
function catalog({
  roles = WORKSPACE_ROLES,
  active = true,
  readOnly = false,
}: Served = {}): object {
  return {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [
      {
        id: "w1",
        label: "mine",
        read_only: readOnly,
        sessions: [{ id: "s1", name: "today", active }],
        agents: roles,
      },
    ],
  };
}

/** Have `socket` receive a Snapshot of s1 with `busy` lanes, whose transcript holds `payloads`. */
function snapshot(socket: Socket, busy: object = {}, ...payloads: object[]): void {
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [{ agent_id: "agent-3", role: "coder" }],
    busy,
    tasks: [],
    steps: [],
    transcript: payloads.map((payload, index) => ({ seq: index + 1, payload })),
  });
}

/**
 * The app over fake sockets, its commands sent as c1, c2 and on, served w1 as `served` says and
 * shown the Snapshot of s1 with `busy` lanes and `payloads`.
 */
function viewing(served: Served = {}, busy: object = {}, ...payloads: object[]): Socket {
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
  receive(socket, catalog(served), null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  snapshot(socket, busy, ...payloads);
  return socket;
}

/** An assistant message of agent-3 saying `text`. */
function said(text: string): object {
  return { type: "assistant_message", agent_id: "agent-3", turn_id: "u1", text };
}

/** Press the key `key`, with `init`'s modifiers, on `target`. */
function press(key: string, init: KeyboardEventInit = {}, target: Element = document.body): void {
  act(() => {
    fireEvent.keyDown(target, { key, ...init });
  });
}

/** The prompt's box. */
function box(): HTMLTextAreaElement {
  return screen.getByRole("textbox", { name: /^Prompt/ }) as HTMLTextAreaElement;
}

/** The prompt's title. */
function title(): string {
  return box().labels?.[0]?.textContent ?? "";
}

/** Type `text` into the prompt, jumping to it first with `i`. */
function type(text: string): void {
  press("i");
  act(() => {
    fireEvent.change(box(), { target: { value: text } });
  });
}

/** Press `enter` in the prompt. */
function send(): void {
  press("Enter", {}, box());
}

/** The SendMessage commands sent, as `[agent, text]`. */
function messages(socket: Socket): [string, string][] {
  return socket()
    .commands()
    .flatMap(({ payload }) =>
      payload.type === "send_message" ? [[payload.agent, payload.text] as [string, string]] : [],
    );
}

/** The id of the command sent last. */
function lastId(socket: Socket): string {
  return socket().commands().at(-1)?.command_id ?? "";
}

/** The note by the prompt, if it says one. */
function note(): string | null {
  return screen.queryByRole("alert")?.textContent ?? null;
}

/** Show the conversation's tab named `name`. */
function showTab(name: string): void {
  fireEvent.click(screen.getByRole("tab", { name }));
}

/** The window selected: which of the conversation, the detail pane and the prompt is outlined. */
function selected(): string[] {
  const windows: [string, Element | null][] = [
    ["conversation", screen.getByRole("region", { name: /^Conversation/ })],
    ["detail", screen.queryByRole("region", { name: /^Detail/ })],
    ["prompt", box().closest(".composer")],
    ["steps", screen.queryByRole("region", { name: "Verification steps" })],
    ["tasks", screen.queryByRole("region", { name: /^Task list/ })],
  ];
  return windows.flatMap(([name, window]) => (window?.matches(".selected") ? [name] : []));
}

test("enter on the planner's tab sends the prompt to the planner", () => {
  const socket = viewing();
  showTab("planner");
  type("hello");

  send();

  expect(messages(socket)).toEqual([["planner", "hello"]]);
  expect(title()).toBe("Prompt · planner · busy");
});

test("the send button sends the typed prompt as enter does", () => {
  const socket = viewing();
  type("hello");

  const button = screen.getByRole("button", { name: "Send" });
  fireEvent.click(button);

  expect(button.title).toBe("Send (enter)");
  expect(messages(socket)).toEqual([["planner", "hello"]]);
});

test("the recipient chip shows the seat's role, and a click talks to the next, as alt+t does", () => {
  viewing();
  showTab("planner");
  const recipient = () => document.querySelector(".chip.recipient") as HTMLElement;
  expect(recipient().textContent).toBe("planner");
  expect(recipient().title).toBe("Next conversation (alt+t)");

  fireEvent.click(recipient());

  expect(recipient().textContent).toBe("architect");
  expect(title()).toBe("Prompt · architect");
});

test("the prompt clears once its message is accepted", () => {
  const socket = viewing();
  type("hello");
  send();

  receive(socket, { type: "command_accepted", command_id: lastId(socket) }, null);

  expect(box().value).toBe("");
});

test("on the architect's tab the prompt talks to the architect", () => {
  const socket = viewing();
  showTab("architect");
  type("hello");

  send();

  expect(title()).toBe("Prompt · architect · busy");
  expect(box().placeholder).toBe("Press i to talk to architect, esc to stop typing");
  expect(messages(socket)).toEqual([["architect", "hello"]]);
});

test("typing in the prompt leaves the conversation's timeline as it was", () => {
  const socket = viewing({}, {}, said("one"), said("two"));
  type("h");
  vi.mocked(findCollapse).mockClear();

  type("hello");

  expect(findCollapse).not.toHaveBeenCalled();
  receive(socket, said("three"));
  expect(findCollapse).toHaveBeenCalledTimes(3);
});

test("on All the prompt talks to the planner", () => {
  viewing();

  expect(title()).toBe("Prompt · planner");
  expect(box().placeholder).toBe("Press i to talk to planner, esc to stop typing");
});

test("enter while the planner is busy warns and keeps the text", () => {
  const socket = viewing({}, { planner: true });
  type("hello");

  send();

  expect(title()).toBe("Prompt · planner · busy");
  expect(note()).toBe("planner is busy");
  expect(box().value).toBe("hello");
  expect(messages(socket)).toEqual([]);
});

test("the title follows the role's lane as it grows busy and free", () => {
  const socket = viewing();

  receive(socket, { type: "busy_changed", lane: "planner", busy: true });
  const busy = title();
  receive(socket, { type: "busy_changed", lane: "planner", busy: false });

  expect([busy, title()]).toEqual(["Prompt · planner · busy", "Prompt · planner"]);
});

test("the busy warning names the role answering in the lane", () => {
  const helper = { ...role("helper", true, "planner"), label: "Helper" };
  const socket = viewing({ roles: [...WORKSPACE_ROLES, helper] });
  receive(socket, { type: "message_sent", agent: "planner", command_id: "x", text: "go" });
  receive(socket, { type: "busy_changed", lane: "planner", busy: true });
  fireEvent.click(screen.getByRole("tab", { name: /helper$/ }));
  type("hello");

  send();

  expect(note()).toBe("planner is busy");
});

/** The app viewing s1 with a helper sharing the planner's lane, labelled Helper. */
function viewingHelper(): Socket {
  const helper = { ...role("helper", true, "planner"), label: "Helper" };
  return viewing({ roles: [...WORKSPACE_ROLES, helper] });
}

/** Send `hello` to the helper, from its tab. */
function sendToHelper(): void {
  fireEvent.click(screen.getByRole("tab", { name: /helper$/ }));
  type("hello");
  send();
}

test("a new Snapshot forgets who was answering in the lane", () => {
  const socket = viewingHelper();
  receive(socket, { type: "message_sent", agent: "planner", command_id: "x", text: "go" });
  snapshot(socket, { planner: true });

  sendToHelper();

  expect(note()).toBe("Helper is busy");
});

test("a message sent on another session leaves who answers in the lane alone", () => {
  const socket = viewingHelper();
  receive(socket, { type: "message_sent", agent: "planner", command_id: "x", text: "go" }, "s2");
  receive(socket, { type: "busy_changed", lane: "planner", busy: true });

  sendToHelper();

  expect(note()).toBe("Helper is busy");
});

test("a message sent on another workspace leaves who answers in the lane alone", () => {
  const socket = viewingHelper();
  seq += 1;
  const payload = { type: "message_sent", agent: "planner", command_id: "x", text: "go" };
  act(() => socket().receive({ seq, session: "s1", workspace: "w2", payload }));
  receive(socket, { type: "busy_changed", lane: "planner", busy: true });

  sendToHelper();

  expect(note()).toBe("Helper is busy");
});

test("the prompt names a labelled role by label, and sends and titles it by name", () => {
  const roles = [
    { ...role("planner", true, "planner"), label: "Planner" },
    { ...role("architect", true, "planner"), label: "Architect" },
  ];
  const socket = viewing({ roles });
  const shown = [box().placeholder, title()];
  type("hello");
  send();
  const sent = messages(socket);
  receive(socket, { type: "command_accepted", command_id: lastId(socket) }, null);
  receive(socket, { type: "message_sent", agent: "architect", command_id: "x", text: "go" });
  receive(socket, { type: "busy_changed", lane: "planner", busy: true });
  type("again");

  send();

  expect(shown).toEqual(["Press i to talk to Planner, esc to stop typing", "Prompt · planner"]);
  expect(sent).toEqual([["planner", "hello"]]);
  expect(note()).toBe("Architect is busy");
});

test("a refused message keeps the text and shows why", () => {
  const socket = viewing();
  type("hello");
  send();

  receive(
    socket,
    {
      type: "command_refused",
      command_id: lastId(socket),
      code: "invalid",
      message: "No such role",
    },
    null,
  );

  expect(note()).toBe("No such role");
  expect(box().value).toBe("hello");
  expect(title()).toBe("Prompt · planner");
});

test("the prompt marks its role busy from the moment it sends, as the TUI's does", () => {
  const socket = viewing();
  type("hello");
  send();
  const sent = title();
  type("again");

  send();

  expect(sent).toBe("Prompt · planner · busy");
  expect(note()).toBe("planner is busy");
  expect(messages(socket)).toEqual([["planner", "hello"]]);
  expect(screen.getByRole("tab", { name: "planner" }).querySelector(".live")).not.toBeNull();
});

test("an accepted prompt keeps its role busy until the control plane frees the lane", () => {
  const socket = viewing();
  type("hello");
  send();
  receive(socket, { type: "command_accepted", command_id: lastId(socket) }, null);
  const accepted = title();

  receive(socket, { type: "busy_changed", lane: "planner", busy: false });

  expect([accepted, title()]).toEqual(["Prompt · planner · busy", "Prompt · planner"]);
});

test("a prompt refused as busy keeps its role busy, another turn holding the lane", () => {
  const socket = viewing();
  type("hello");
  send();

  receive(
    socket,
    { type: "command_refused", command_id: lastId(socket), code: "busy", message: "Busy" },
    null,
  );

  expect(title()).toBe("Prompt · planner · busy");
});

test("sending while the link is down keeps the text and says Not connected", () => {
  const socket = viewing();
  act(() => socket().closeWith(1006));
  type("hello");

  send();

  expect(note()).toBe("Not connected");
  expect(box().value).toBe("hello");
  expect(title()).toBe("Prompt · planner");
});

test("sending again clears the note", () => {
  const socket = viewing({}, { planner: true });
  type("hello");
  send();
  receive(socket, { type: "busy_changed", lane: "planner", busy: false });

  send();

  expect(note()).toBeNull();
  expect(messages(socket)).toEqual([["planner", "hello"]]);
});

test("the prompt edited before its acceptance stays as edited", () => {
  const socket = viewing();
  type("hello");
  send();
  act(() => {
    fireEvent.change(box(), { target: { value: "hello there" } });
  });

  receive(socket, { type: "command_accepted", command_id: lastId(socket) }, null);

  expect(box().value).toBe("hello there");
});

test("a blank prompt sends nothing", () => {
  const socket = viewing();
  type("  \n ");

  send();

  expect(messages(socket)).toEqual([]);
});

test("pasted newlines are kept and sent", () => {
  const socket = viewing();
  type("a\nb");

  send();

  expect(box().value).toBe("a\nb");
  expect(messages(socket)).toEqual([["planner", "a\nb"]]);
});

/** Have the prompt's box lay its text out `height` pixels high. */
function layOut(height: number): void {
  Object.defineProperty(box(), "scrollHeight", { configurable: true, value: height });
}

test("the box starts a line high and fits its height to its text as it changes", () => {
  viewing();
  expect(box().rows).toBe(1);

  layOut(72);
  type("a long line that wraps onto three");
  expect(box().style.height).toBe("72px");

  layOut(24);
  type("");
  expect(box().style.height).toBe("24px");
});

/** A stand-in `ResizeObserver` that keeps its callback, to call as the box is resized. */
class FakeResizeObserver {
  static last: FakeResizeObserver | null = null;
  readonly callback: ResizeObserverCallback;
  observed = false;

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    FakeResizeObserver.last = this;
  }

  observe(): void {
    this.observed = true;
  }

  disconnect(): void {
    this.observed = false;
  }

  /** Report the box resized to `width` pixels wide, or no entry at all. */
  resize(width: number | null): void {
    const entries = width === null ? [] : [{ contentRect: { width, height: 24 } }];
    act(() => this.callback(entries as unknown as ResizeObserverEntry[], this as never));
  }
}

test("the box refits when its width changes, and stops watching once gone", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  viewing();
  type("a long line that wraps");
  const observer = FakeResizeObserver.last as FakeResizeObserver;

  layOut(96);
  observer.resize(300);
  expect(box().style.height).toBe("96px");
  layOut(48);
  observer.resize(300);
  observer.resize(null);
  expect(box().style.height).toBe("96px");
  observer.resize(600);
  expect(box().style.height).toBe("48px");
  expect(observer.observed).toBe(true);
  cleanup();
  expect(observer.observed).toBe(false);
  vi.unstubAllGlobals();
});

test("shift+enter neither sends nor types a newline", () => {
  const socket = viewing();
  type("hello");
  const pressed = new KeyboardEvent("keydown", {
    key: "Enter",
    shiftKey: true,
    bubbles: true,
    cancelable: true,
  });

  act(() => {
    box().dispatchEvent(pressed);
  });

  expect(pressed.defaultPrevented).toBe(true);
  expect(messages(socket)).toEqual([]);
});

test("enter confirming an IME conversion sends nothing, and a plain enter then sends", () => {
  const socket = viewing();
  showTab("planner");
  type("こんにちは");

  press("Enter", { isComposing: true }, box());
  const composing = [messages(socket), box().value];
  send();

  expect(composing).toEqual([[], "こんにちは"]);
  expect(messages(socket)).toEqual([["planner", "こんにちは"]]);
});

test("while viewing a session read-only with no session active, enter sends nothing", () => {
  const socket = viewing();
  receive(socket, catalog({ active: false }), null);
  type("hello");

  send();

  expect(box().placeholder).toBe("Press i to talk to planner, esc to stop typing");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(messages(socket)).toEqual([]);
});

test("viewing a session read-only, the banner says the active one waits for a coder", () => {
  const socket = viewing();
  expect(document.querySelector(".banner.viewing .banner-text")).toBeNull();
  const waiting = {
    id: "s0",
    name: "main",
    active: true,
    state: "running",
    activity: [
      { kind: "task_run", task_id: "t1" },
      { kind: "waiting_for_coder", position: 2 },
    ],
  };
  const served = catalog({ active: false }) as { workspaces: { sessions: object[] }[] };
  served.workspaces[0]?.sessions.push(waiting);

  receive(socket, served, null);

  expect(document.querySelector(".banner.viewing .banner-text")?.textContent).toBe(
    "viewing today; main is waiting for a coder: 2nd in line (enter to switch when it's idle)",
  );
});

test("the title says read-only while another orbit owns the repository", () => {
  viewing({ readOnly: true });

  expect(title()).toBe("Prompt · planner · read-only");
});

test("i focuses the prompt and esc stops typing", () => {
  viewing();

  press("i");
  const focused = document.activeElement === box();
  press("Escape", {}, box());

  expect(focused).toBe(true);
  expect(document.activeElement).toBe(document.body);
  expect(selected()).toEqual(["prompt"]);
});

test("focusing the box selects the prompt", () => {
  viewing();

  act(() => {
    fireEvent.focus(box());
  });

  expect(selected()).toEqual(["prompt"]);
});

test("j from the conversation selects the prompt, and k goes back", () => {
  viewing();

  press("j");
  const below = selected();
  press("k");

  expect([below, selected()]).toEqual([["prompt"], ["conversation"]]);
});

test("from the prompt h reaches no window, and l the verification steps", () => {
  viewing();
  press("j");

  press("h");
  expect(selected()).toEqual(["prompt"]);
  press("l");
  expect(selected()).toEqual(["steps"]);
});

const call = {
  type: "tool_call_started",
  agent_id: "agent-3",
  turn_id: "u1",
  call_id: "k1",
  name: "Bash",
  arguments: { command: "ls" },
};

test("with the detail pane open, j and k move through the pane", () => {
  viewing({}, {}, call);
  press("Enter");
  press("Enter");
  press("Tab");
  press("Escape");

  press("j");
  const fromPane = selected();
  press("k");
  const fromPrompt = selected();
  press("j");

  expect([fromPane, fromPrompt, selected()]).toEqual([["prompt"], ["conversation"], ["detail"]]);
});

test("with the detail pane open, l from the pane or the prompt skips the sidebar it covers", () => {
  viewing({}, {}, call);
  press("Enter");
  press("Enter");
  press("Tab");
  press("Escape");

  // The pane fills the sidebar's column, so its windows are skipped, as when ctrl+b hides it.
  press("l");
  expect(selected()).toEqual(["detail"]);
  expect(screen.queryByRole("region", { name: /^Detail/ })).not.toBeNull();
  press("j");
  press("l");
  expect(selected()).toEqual(["prompt"]);
});

test("the pane's keys go with the prompt selected", () => {
  viewing({}, {}, call);
  press("Enter");
  press("Enter");
  press("Tab");
  press("Escape");
  press("j");

  press("Escape", {}, box());

  expect(screen.queryByRole("region", { name: /^Detail/ })).not.toBeNull();
});

test("a new Snapshot keeps the prompt selected", () => {
  const socket = viewing();
  press("j");

  snapshot(socket);

  expect(selected()).toEqual(["prompt"]);
});

/** The sheet of keyboard shortcuts, if it shows. */
function findSheet(): HTMLElement | null {
  return screen.queryByRole("dialog", { name: "Keyboard shortcuts" });
}

/** The types of the commands `socket` was sent after the handshake. */
function listSentTypes(socket: Socket): string[] {
  return socket()
    .commands()
    .map(({ payload }) => payload.type)
    .filter((type) => !["hello", "watch", "attach"].includes(type));
}

test("? with nothing open shows the shortcut sheet, and esc closes it", () => {
  viewing();

  press("?", { shiftKey: true });
  const shown = findSheet();
  press("Escape", {}, document.activeElement ?? document.body);

  expect(shown).not.toBeNull();
  expect(findSheet()).toBeNull();
});

test("the shortcut sheet focuses its filter box, which narrows its keys", () => {
  viewing();
  press("?", { shiftKey: true });
  const filter = within(findSheet() as HTMLElement).getByRole("textbox", { name: "Filter…" });

  act(() => {
    fireEvent.change(filter, { target: { value: "stop" } });
  });

  expect(document.activeElement).toBe(filter);
  expect(
    within(findSheet() as HTMLElement)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Stop runctrl+s", "Stop turnctrl+x"]);
});

test("the shortcut sheet says when its filter keeps no key, and its Close button closes it", () => {
  viewing();
  press("?", { shiftKey: true });
  const filter = within(findSheet() as HTMLElement).getByRole("textbox", { name: "Filter…" });

  act(() => {
    fireEvent.change(filter, { target: { value: "zzz" } });
  });
  const said = findSheet()?.textContent;
  fireEvent.click(within(findSheet() as HTMLElement).getByRole("button", { name: "Close" }));

  expect(said).toContain("No key matches.");
  expect(findSheet()).toBeNull();
});

test("while the shortcut sheet shows, ctrl+r sends nothing", () => {
  const socket = viewing();
  press("?", { shiftKey: true });

  press("r", { ctrlKey: true, code: "KeyR" });

  expect(findSheet()).not.toBeNull();
  expect(listSentTypes(socket)).toEqual([]);
});

test("typing ? in the prompt types it and opens nothing", () => {
  viewing();
  press("i");

  const typed = fireEvent.keyDown(box(), { key: "?", shiftKey: true });

  expect(typed).toBe(true);
  expect(findSheet()).toBeNull();
});

test("the composer's note says to press ? for shortcuts, and no footer of keys shows", () => {
  viewing();
  const hint = document.querySelector(".composer-note .shortcuts-hint");

  expect(hint?.textContent).toBe("Press ? for shortcuts");
  expect(hint?.querySelector("kbd")?.textContent).toBe("?");
  expect(document.querySelector('[aria-label="Keys"]')).toBeNull();
});

test("the composer's note leaves the whole hint, its ? included, to assistive technology", () => {
  viewing();
  const hint = document.querySelector(".composer-note .shortcuts-hint");

  expect(hint?.querySelector("kbd")?.closest('[aria-hidden="true"]')).toBeNull();
  expect(hint?.querySelectorAll('[aria-hidden="true"]')).toHaveLength(0);
});
