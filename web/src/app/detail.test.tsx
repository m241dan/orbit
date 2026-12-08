/** The conversation's detail pane in the app: opening it, following its call, scrolling and copying. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { Clipboard } from "../link/clipboard";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { detailBody, readDetailDiff, readDetailHead } from "../view/detail";
import { App } from "./App";
import { startLink } from "./connect";

// The detail view as it is, its body, head and diff wrapped in spies so tests can count how often they're built.
vi.mock("../view/detail", async (importActual) => {
  const actual = await importActual<typeof import("../view/detail")>();
  return {
    ...actual,
    detailBody: vi.fn(actual.detailBody),
    readDetailDiff: vi.fn(actual.readDetailDiff),
    readDetailHead: vi.fn(actual.readDetailHead),
  };
});

type Socket = () => FakeSocket;

let seq = 1000;

/** Have `socket` receive `payload`, an event of s1 on w1. */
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

/** What a test drives: the socket, the clock, and the clipboard the app copies to. */
interface Viewed {
  readonly socket: Socket;
  readonly clock: FakeClock;
  readonly clipboard: ReturnType<typeof fakeClipboard>;
}

/**
 * The app over fake sockets, copying to `clipboard`, shown the Snapshot of s1 on w1 whose
 * transcript holds `payloads`, with agent-3 running on task 8.
 */
function viewing(payloads: readonly object[], clipboard = fakeClipboard()): Viewed {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} clipboard={clipboard} />);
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
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [{ agent_id: "agent-3", role: "coder", task_id: "8" }],
    busy: {},
    tasks: [],
    steps: [],
    transcript: payloads.map((payload, index) => ({ seq: 101 + index, session: "s1", payload })),
  });
  return { socket, clock: fakes.clock, clipboard };
}

/** The tool call `name` with `args` starting, as `id`. */
function calling(name: string, args: object, id = "k1"): object {
  return {
    type: "tool_call_started",
    agent_id: "agent-3",
    turn_id: "u1",
    call_id: id,
    name,
    arguments: args,
  };
}

/** The tool call `id` finishing with `output`. */
function output(text: string, id = "k1", isError = false): object {
  return {
    type: "tool_call_finished",
    agent_id: "agent-3",
    turn_id: "u1",
    call_id: id,
    output: text,
    is_error: isError,
  };
}

const notice = { type: "notice", message: "hello" };

/** Press the key `key`. */
function press(key: string): void {
  act(() => {
    fireEvent.keyDown(document, { key });
  });
}

/** The detail pane, if it's open. */
function pane(): HTMLElement | null {
  return screen.queryByRole("region", { name: /^Detail/ });
}

/** The open detail pane. */
function shownPane(): HTMLElement {
  const shown = pane();
  if (shown === null) {
    throw new Error("The detail pane isn't open.");
  }
  return shown;
}

/** The lines the open pane shows besides a diff, rules as `—`. */
function paneLines(): string[] {
  const rows = shownPane().querySelector(".inspector-rows") as HTMLElement;
  return [...rows.children].map((row) => (row.tagName === "HR" ? "—" : (row.textContent ?? "")));
}

/** The lines of the diff the open pane shows: each line's number, marker and text, by `|`. */
function diffLines(): string[] {
  const lines = shownPane().querySelectorAll(".diff .ln, .diff .hunk");
  return [...lines].map((line) =>
    line.className === "hunk"
      ? (line.textContent ?? "")
      : [...line.children].map((part) => part.textContent ?? "").join("|"),
  );
}

/** The open pane's scrolling body. */
function paneBody(): HTMLElement {
  return shownPane().querySelector(".inspector-body") as HTMLElement;
}

/** The text drawn in `tone` in the open pane. */
function inTone(tone: string): string[] {
  return [...shownPane().querySelectorAll(`.tone-${tone}`)].map((span) => span.textContent ?? "");
}

/** Activate the conversation and open the pane on its latest entry, a call. */
function openOnLatest(): void {
  press("Enter");
  press("Enter");
}

/** Let the clipboard's promise settle. */
async function settleClipboard(): Promise<void> {
  await act(async () => {});
}

test("enter on a marked Read call opens the pane on it, which follows it as it finishes", () => {
  const { socket } = viewing([]);
  receive(socket, calling("Read", { file_path: "a.py", offset: 5 }));

  openOnLatest();

  expect(shownPane().getAttribute("aria-label")).toBe("Detail · Read a.py");
  expect(paneLines()).toEqual(["a.py (offset 5)", "—", "waiting for output…"]);
  receive(socket, output("     5→x = 1\n     6→y = 2"));
  expect(paneLines()).toEqual(["a.py (offset 5)", "—", "5 x = 1", "6 y = 2"]);
});

test("enter on an entry that isn't a call opens no pane", () => {
  viewing([notice]);

  openOnLatest();

  expect(pane()).toBeNull();
});

test("an Edit's pane, in the panel's column, numbers its removed lines old and its added lines new", () => {
  const updated = "The file a.py has been updated.\n    10→a\n    11→B\n    12→c\n    13→d";
  viewing([
    calling("Edit", { file_path: "a.py", old_string: "a\nb\nc", new_string: "a\nB\nc\nd" }),
    output(updated),
  ]);

  openOnLatest();

  expect(shownPane().parentElement?.className).toBe("app");
  expect(screen.queryByRole("region", { name: /^Task list/ })).toBeNull();
  expect(within(shownPane()).getByText("Edit").className).toBe("role-tag");
  expect(shownPane().querySelector(".inspector-title")?.textContent).toBe("a.py");
  expect(shownPane().querySelector(".diff-head")?.textContent).toBe("a.py");
  expect(diffLines()).toEqual(["10| |a", "11|−|b", "11|+|B", "12| |c", "13|+|d"]);
  expect([...shownPane().querySelectorAll(".ln.d .n")].map((each) => each.textContent)).toEqual([
    "11",
  ]);
  expect([...shownPane().querySelectorAll(".ln.a .n")].map((each) => each.textContent)).toEqual([
    "11",
    "13",
  ]);
  expect(shownPane().querySelector(".inspector-maker")?.textContent).toBe("agent-3 · task 8+2 −1");
  expect(inTone("dim")[0]).toBe("The file a.py has been updated.");
});

test("closing the pane by its button shows the task list again", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();

  fireEvent.click(within(shownPane()).getByRole("button", { name: "Close the detail pane" }));

  expect(pane()).toBeNull();
  expect(screen.getByRole("region", { name: /^Task list/ })).toBeTruthy();
});

test("with the panel hidden by ctrl+b, the pane shows while open and the panel's hidden after", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  act(() => {
    fireEvent.keyDown(document, { key: "b", ctrlKey: true });
  });
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();

  openOnLatest();
  expect(shownPane().parentElement?.getAttribute("data-panel")).toBe("open");
  press("Escape");

  expect(pane()).toBeNull();
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
  expect(document.querySelector(".app")?.getAttribute("data-panel")).toBe("closed");
});

test("the Copy button writes the call's whole output to the clipboard, as y does", async () => {
  const { clipboard } = viewing([calling("Bash", { command: "ls" }), output("a\nb")]);
  openOnLatest();

  fireEvent.click(within(shownPane()).getByRole("button", { name: "Copy" }));
  await settleClipboard();

  expect(clipboard.written).toEqual(["a\nb"]);
  expect(within(shownPane()).getByRole("status").textContent).toBe("Copied 2 lines");
  expect(within(shownPane()).getByRole("button", { name: "Close the detail pane" }).title).toBe(
    "Close (esc)",
  );
});

test("the pane names an agent that isn't running by its id alone, without an avatar", () => {
  viewing([{ ...calling("Bash", { command: "ls" }), agent_id: "agent-4" }]);

  openOnLatest();

  expect(shownPane().querySelector(".inspector-maker")?.textContent).toBe("agent-4");
  expect(shownPane().querySelector(".inspector-maker .avatar")).toBeNull();
});

test("the pane names who made the call and the task they work on", () => {
  viewing([calling("Bash", { command: "ls" })]);

  openOnLatest();

  expect(shownPane().querySelector(".inspector-maker")?.textContent).toBe("agent-3 · task 8");
  expect(shownPane().querySelector(".inspector-maker .avatar")).not.toBeNull();
});

test("an unrelated event keeps an Edit's pane as it was, while an update of its call redraws it", () => {
  const { socket } = viewing([
    calling("Edit", { file_path: "a.py", old_string: "a\nb", new_string: "a\nB" }),
  ]);
  openOnLatest();
  const line = shownPane().querySelector(".diff .ln");
  vi.mocked(detailBody).mockClear();
  vi.mocked(readDetailDiff).mockClear();
  vi.mocked(readDetailHead).mockClear();

  receive(socket, { type: "assistant_message", agent_id: "agent-4", turn_id: "u9", text: "hi" });

  expect(detailBody).not.toHaveBeenCalled();
  expect(readDetailDiff).not.toHaveBeenCalled();
  expect(readDetailHead).not.toHaveBeenCalled();
  expect(shownPane().querySelector(".diff .ln")).toBe(line);
  receive(socket, output("Updated."));
  expect(detailBody).toHaveBeenCalledTimes(1);
  expect(readDetailDiff).toHaveBeenCalledTimes(1);
  expect(readDetailHead).toHaveBeenCalledTimes(1);
  expect(paneLines().at(-1)).toBe("Updated.");
});

test("a multi-edit's pane separates its edits", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "c" },
  ];
  viewing([calling("MultiEdit", { file_path: "a.py", edits }), output("Updated.")]);

  openOnLatest();

  expect(diffLines()).toEqual(["|−|a", "|+|b", "⋯", "| |c"]);
});

test("a request's pane shows the request, then orbit's reply", () => {
  const { socket } = viewing([]);
  receive(socket, {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "r1",
    tool: "complete_task",
    arguments: { summary: "Done" },
  });
  receive(socket, {
    type: "agent_reply",
    agent_id: "agent-3",
    request_id: "r1",
    text: "Verified.",
  });

  openOnLatest();

  expect(paneLines()).toEqual(["{", '  "summary": "Done"', "}", "—", "orbit: Verified."]);
});

test("y writes the call's whole output to the clipboard, saying Copied briefly", async () => {
  const { clipboard, clock } = viewing([calling("Bash", { command: "ls" }), output("a\nb")]);
  openOnLatest();

  press("y");
  await settleClipboard();

  expect(clipboard.written).toEqual(["a\nb"]);
  expect(within(shownPane()).getByRole("status").textContent).toBe("Copied 2 lines");
  act(() => clock.advance(2000));
  expect(within(shownPane()).queryByRole("status")).toBeNull();
});

test("a second copy says Copied for its own while", async () => {
  const { clock } = viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();
  press("y");
  await settleClipboard();
  act(() => clock.advance(1500));

  press("y");
  await settleClipboard();
  act(() => clock.advance(1500));

  expect(within(shownPane()).getByRole("status").textContent).toBe("Copied 1 line");
});

test("a write the browser refuses shows its error", async () => {
  viewing([calling("Bash", { command: "ls" }), output("a")], fakeClipboard(new Error("denied")));
  openOnLatest();

  press("y");
  await settleClipboard();

  expect(within(shownPane()).getByRole("status").textContent).toBe("Couldn't copy: Error: denied");
});

test("y copies nothing while the pane shows an entry without a call", async () => {
  const { clipboard } = viewing([calling("Bash", { command: "ls" }), output("a"), notice]);
  press("Enter");
  press("k");
  press("Enter");
  press("j");

  press("y");
  await settleClipboard();

  expect(paneLines()).toEqual(["No details for this entry"]);
  expect(clipboard.written).toEqual([]);
});

test("J and K scroll the pane a line at a time from the conversation", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();

  press("J");
  press("J");
  expect(paneBody().scrollTop).toBe(32);
  paneBody().style.lineHeight = "20px";
  press("K");
  expect(paneBody().scrollTop).toBe(12);
});

test("tab selects the pane, where j and k scroll it and esc leaves it open", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();

  press("Tab");
  expect(shownPane().className).toBe("panel inspector active");
  press("j");
  press("j");
  press("k");
  expect(paneBody().scrollTop).toBe(16);
  press("Escape");
  expect(shownPane().className).toBe("panel inspector selected");
});

test("on the pane left, enter activates it again, and esc closes it", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();
  press("Tab");
  press("Escape");

  press("Enter");
  expect(shownPane().className).toBe("panel inspector active");
  press("Escape");
  press("Escape");
  expect(pane()).toBeNull();
  expect(screen.getByRole("region", { name: /^Conversation/ }).className).toContain("selected");
});

test("k from the pane goes back to the conversation, and j selects the pane again", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();
  press("Tab");
  press("Escape");

  press("k");
  expect(shownPane().className).toBe("panel inspector");
  press("j");
  expect(shownPane().className).toBe("panel inspector selected");
});

test("l from the pane or the conversation skips the task list the pane covers, whose keys don't act", () => {
  const { socket } = viewing([calling("Bash", { command: "ls" }), output("a")]);
  receive(socket, {
    type: "tasks_changed",
    tasks: [{ id: "7", status: "pending", task: { prompt: "Add a flag" } }],
  });
  openOnLatest();
  press("Tab");
  press("Escape");
  const sent = socket().commands().length;

  for (const key of ["l", "x", "a"]) {
    press(key);
  }
  expect(shownPane().className).toBe("panel inspector selected");
  for (const key of ["k", "l", "x", "a"]) {
    press(key);
  }

  expect(screen.getByRole("region", { name: /^Conversation/ }).className).toContain("selected");
  expect(socket().commands()).toHaveLength(sent);
  expect(screen.queryByRole("region", { name: /^Task list/ })).toBeNull();
  press("Escape");
  press("Escape");
  expect(pane()).toBeNull();
  expect(screen.getByRole("region", { name: /^Task list/ }).className).not.toContain("selected");
});

test("esc from the conversation closes the pane; again, leaves", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);
  openOnLatest();

  press("Escape");
  expect(pane()).toBeNull();
  press("Escape");
  press("Enter");
  expect(pane()).toBeNull();
});

test("a new entry shown starts the pane at the top", () => {
  viewing([
    calling("Bash", { command: "ls" }, "k1"),
    output("a", "k1"),
    calling("Bash", { command: "pwd" }, "k2"),
    output("b", "k2"),
  ]);
  openOnLatest();
  press("J");

  press("k");

  expect(paneBody().scrollTop).toBe(0);
  expect(paneLines()[0]).toBe("$ ls");
});

test("the pane keeps its place as the call it shows finishes", () => {
  const { socket } = viewing([calling("Bash", { command: "ls" })]);
  openOnLatest();
  press("J");

  receive(socket, output("a"));

  expect(paneLines()).toEqual(["$ ls", "—", "a"]);
  expect(paneBody().scrollTop).toBe(16);
});

test("a click on a call opens the pane, a click on the pane selects it, and its close button closes it", () => {
  viewing([calling("Bash", { command: "ls" }), output("a"), notice]);
  fireEvent.click(screen.getByRole("button", { name: "1 tool call Bash" }));
  const call = screen.getByRole("option", { name: "Bash ls" });

  fireEvent.click(call);
  expect(paneLines()[0]).toBe("$ ls");
  expect(screen.getByRole("option", { name: "Bash ls" }).getAttribute("aria-selected")).toBe(
    "true",
  );
  fireEvent.click(paneBody());
  expect(shownPane().className).toBe("panel inspector selected");
  fireEvent.click(within(shownPane()).getByRole("button", { name: "Close the detail pane" }));
  expect(pane()).toBeNull();
});

test("y on a Bash call copies its output without its colour escapes", async () => {
  const { clipboard } = viewing([
    calling("Bash", { command: "ls" }),
    output("\u001b[31mred\u001b[0m\nok"),
  ]);
  openOnLatest();

  press("y");
  await settleClipboard();

  expect(clipboard.written).toEqual(["red\nok"]);
});

test("a Bash call's pane draws its output in its colours", () => {
  viewing([calling("Bash", { command: "ls" }), output("\u001b[1;31mred\u001b[0m ok")]);
  openOnLatest();

  const red = within(shownPane()).getByText("red");
  expect(red.style.color).not.toBe("");
  expect(red.style.fontWeight).toBe("bold");
  expect(within(shownPane()).getByText("ok").getAttribute("style")).toBeNull();
  expect(paneLines().at(-1)).toBe("red ok");
});

test("a Read call's pane highlights its lines by the file's type", () => {
  viewing([calling("Read", { file_path: "src/x.py" }), output("     1→def go():")]);
  openOnLatest();

  expect(within(shownPane()).getByText("def").className).toBe("tone-plain hljs-keyword");
});

test("enter onto a latest call in a collapsed group expands it and marks the call", () => {
  viewing([calling("Bash", { command: "ls" }), output("a")]);

  press("Enter");

  expect(
    screen.getByRole("button", { name: "1 tool call Bash" }).getAttribute("aria-expanded"),
  ).toBe("true");
  expect(screen.getByRole("option", { name: "Bash ls" }).getAttribute("aria-selected")).toBe(
    "true",
  );
});

test("k onto a call in a collapsed group expands it and marks the call, and enter opens the pane on it", () => {
  viewing([notice, calling("Bash", { command: "ls" }), output("a"), { ...notice, message: "bye" }]);
  press("Enter");
  expect(screen.queryByRole("option")).toBeNull();

  press("k");

  expect(
    screen.getByRole("button", { name: "1 tool call Bash" }).getAttribute("aria-expanded"),
  ).toBe("true");
  expect(screen.getByRole("option", { name: "Bash ls" }).getAttribute("aria-selected")).toBe(
    "true",
  );
  press("Enter");
  expect(paneLines()[0]).toBe("$ ls");
});
