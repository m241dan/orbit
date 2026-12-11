/** Attaching files in the app's composer: picking, dropping, removing, sending and clearing them. */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

/** The app over fake sockets, its commands sent as c1, c2 and on, viewing s1 on w1. */
function viewing(): Socket {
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
          read_only: false,
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: [],
  });
  return socket;
}

/** The prompt's box. */
function box(): HTMLTextAreaElement {
  return screen.getByRole("textbox", { name: /^Prompt/ }) as HTMLTextAreaElement;
}

/** Type `text` into the prompt, jumping to it first with `i`. */
function type(text: string): void {
  fireEvent.keyDown(document.body, { key: "i" });
  act(() => {
    fireEvent.change(box(), { target: { value: text } });
  });
}

/** The attach button. */
function attachButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Attach files" }) as HTMLButtonElement;
}

/** The files named as `files`' keys, holding their values. */
function makeFiles(files: Record<string, string>): File[] {
  return Object.entries(files).map(([name, text]) => new File([text], name));
}

/** Pick `files` with the attach button's chooser. */
async function pick(files: Record<string, string>): Promise<void> {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  await act(async () => {
    fireEvent.change(input, { target: { files: makeFiles(files) } });
  });
}

/** The chips of the files attached, as they read. */
function listChips(): string[] {
  const list = screen.queryByRole("list", { name: "Attached files" });
  return list === null
    ? []
    : within(list)
        .getAllByRole("listitem")
        .map((each) => each.textContent);
}

/** The note by the prompt, if it says one. */
function note(): string | null {
  return screen.queryByRole("alert")?.textContent ?? null;
}

/** The id of the command sent last. */
function lastId(socket: Socket): string {
  return socket().commands().at(-1)?.command_id ?? "";
}

test("picking two files shows a chip for each, naming it and its size", async () => {
  viewing();

  await pick({ "spec.md": "# Spec", "notes.txt": "notes" });

  await waitFor(() => expect(listChips()).toEqual(["spec.md · 6 B", "notes.txt · 5 B"]));
  expect(attachButton().title).toBe("Attach files");
});

test("the attach button opens the file chooser", () => {
  viewing();
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  const clicked = vi.spyOn(input, "click").mockImplementation(() => {});

  fireEvent.click(attachButton());

  expect(clicked).toHaveBeenCalledOnce();
});

test("a chip's ✕ removes its file", async () => {
  viewing();
  await pick({ "spec.md": "# Spec", "notes.txt": "notes" });
  await waitFor(() => expect(listChips()).toHaveLength(2));

  fireEvent.click(screen.getByRole("button", { name: "Remove spec.md" }));

  expect(listChips()).toEqual(["notes.txt · 5 B"]);
});

test("a file dropped on the composer is attached", async () => {
  viewing();
  const composer = box().closest(".composer-wrap") as HTMLElement;

  fireEvent.dragOver(composer);
  await act(async () => {
    fireEvent.drop(composer, { dataTransfer: { files: makeFiles({ "spec.md": "# Spec" }) } });
  });

  await waitFor(() => expect(listChips()).toEqual(["spec.md · 6 B"]));
});

test("a file the composer refuses isn't attached, and the note says why", async () => {
  viewing();

  await pick({ "spec.docx": "x" });

  await waitFor(() => expect(note()).toBe("spec.docx: not a text file, PDF or image"));
  expect(listChips()).toEqual([]);
});

test("on the architect's tab the attach button is disabled, titled why", () => {
  viewing();

  fireEvent.click(screen.getByRole("tab", { name: "architect" }));

  expect(attachButton().disabled).toBe(true);
  expect(attachButton().title).toBe(
    "Architect can't take attachments; only the planner reads them.",
  );
});

test("a file dropped on the architect's tab isn't attached, and the note says why", async () => {
  viewing();
  fireEvent.click(screen.getByRole("tab", { name: "architect" }));
  const composer = box().closest(".composer-wrap") as HTMLElement;

  await act(async () => {
    fireEvent.drop(composer, { dataTransfer: { files: makeFiles({ "spec.md": "# Spec" }) } });
  });

  await waitFor(() =>
    expect(note()).toBe("Architect can't take attachments; only the planner reads them."),
  );
  expect(listChips()).toEqual([]);
});

test("files dropped on the architect's tab are refused without being read", async () => {
  viewing();
  fireEvent.click(screen.getByRole("tab", { name: "architect" }));
  const composer = box().closest(".composer-wrap") as HTMLElement;
  const files = makeFiles({ "spec.md": "# Spec", "notes.txt": "notes" });
  const reads = files.map((file) => vi.spyOn(file, "arrayBuffer"));

  await act(async () => {
    fireEvent.drop(composer, { dataTransfer: { files } });
  });

  await waitFor(() =>
    expect(note()).toBe("Architect can't take attachments; only the planner reads them."),
  );
  expect(reads.map((read) => read.mock.calls.length)).toEqual([0, 0]);
});

test("enter sends the text with the files attached", async () => {
  const socket = viewing();
  type("Build this");
  await pick({ "spec.md": "# Spec" });
  await waitFor(() => expect(listChips()).toHaveLength(1));

  fireEvent.keyDown(box(), { key: "Enter" });

  expect(socket().commands().at(-1)?.payload).toEqual({
    type: "send_message",
    agent: "planner",
    text: "Build this",
    attachments: [{ name: "spec.md", media_type: "text/markdown", content: btoa("# Spec") }],
  });
});

test("once accepted, the text and the chips clear", async () => {
  const socket = viewing();
  type("Build this");
  await pick({ "spec.md": "# Spec" });
  await waitFor(() => expect(listChips()).toHaveLength(1));
  fireEvent.keyDown(box(), { key: "Enter" });

  receive(socket, { type: "command_accepted", command_id: lastId(socket) }, null);

  expect(box().value).toBe("");
  expect(listChips()).toEqual([]);
});

test("once refused, the text and the chips stay, and the note says why", async () => {
  const socket = viewing();
  type("Build this");
  await pick({ "spec.md": "# Spec" });
  await waitFor(() => expect(listChips()).toHaveLength(1));
  fireEvent.keyDown(box(), { key: "Enter" });

  receive(
    socket,
    {
      type: "command_refused",
      command_id: lastId(socket),
      code: "invalid",
      message: "spec.md: not UTF-8 text without NUL bytes",
    },
    null,
  );

  expect(box().value).toBe("Build this");
  expect(listChips()).toEqual(["spec.md · 6 B"]);
  expect(note()).toBe("spec.md: not UTF-8 text without NUL bytes");
});

test("a chooser closed with no files attaches none", async () => {
  viewing();
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;

  await act(async () => {
    fireEvent.change(input, { target: { files: null } });
  });

  expect(listChips()).toEqual([]);
  expect(note()).toBeNull();
});
