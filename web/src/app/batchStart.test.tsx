/** Starting a batch from files chosen in the app: choosing them, what they give, and starting. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { readChosen } from "../view/batchStart";
import { App } from "./App";
import { startLink } from "./connect";

// The chosen files' reading as it is, wrapped in a spy so tests can count how often they're read.
vi.mock("../view/batchStart", async (importActual) => {
  const actual = await importActual<typeof import("../view/batchStart")>();
  return { ...actual, readChosen: vi.fn(actual.readChosen) };
});

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of no workspace. */
function receive(socket: Socket, payload: object): void {
  seq += 1;
  act(() => socket().receive({ seq, session: null, workspace: null, payload }));
}

const MINE = { id: "w1", label: "mine", path: "/src/mine", sessions: [] };
const BATCH = `name = "bug-sweep"
repos = "repos.txt"

[[stages]]
title = "Map"
goal = "Map it."
done = "Mapped."
`;
const SPEC = {
  name: "bug-sweep",
  repos: ["/srv/app", "https://github.com/x/y"],
  parallel: 4,
  hub: null,
  stages: [{ title: "Map", goal: "Map it.", done: "Mapped.", handoff: null }],
};

/** The app over fake sockets, welcomed and serving `mine`, its workspace picker open. */
function serveApp(): Socket {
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
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" });
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces: [MINE] });
  return socket;
}

/** Press the key `key` on the page. */
function press(key: string): void {
  fireEvent.keyDown(document.body, { key });
}

/** The app with the dialog starting a batch open, by `enter` on its row. */
function opened(): Socket {
  const socket = serveApp();
  press("j");
  press("Enter");
  return socket;
}

/** The dialog starting a batch. */
function findDialog(): HTMLElement {
  return screen.getByRole("dialog", { name: "Start a batch" });
}

/** The files named as `files`' keys, holding their values. */
function makeFiles(files: Record<string, string>): File[] {
  return Object.entries(files).map(([name, text]) => new File([text], name));
}

/** Choose `files` in the dialog's file chooser, once they're read. */
async function choose(files: Record<string, string>): Promise<void> {
  const input = within(findDialog()).getByLabelText("Batch file and repository list");
  await act(async () => {
    fireEvent.change(input, { target: { files: makeFiles(files) } });
  });
}

/** What the dialog says of the files chosen. */
function findSaid(): string {
  return within(findDialog()).getByRole("status").textContent ?? "";
}

/** The `StartBatch` commands sent on `socket`. */
function listStarts(socket: Socket) {
  return socket()
    .commands()
    .filter((command) => command.payload.type === "start_batch");
}

/** The button `name` of the dialog. */
function findButton(name: string): HTMLButtonElement {
  return within(findDialog()).getByRole("button", { name }) as HTMLButtonElement;
}

afterEach(() => {
  vi.restoreAllMocks();
});

test("enter on Start a batch from a file… opens the dialog, asking for the files", () => {
  opened();

  expect(findSaid()).toBe(
    "Choose the batch file and the repository list it names, together, or drop them here.",
  );
  expect(findButton("Start").disabled).toBe(true);
  expect(document.activeElement).toBe(findDialog());
});

test("opening the dialog opens its file chooser, once", () => {
  const click = vi.spyOn(HTMLInputElement.prototype, "click");

  opened();

  expect(click).toHaveBeenCalledTimes(1);
  expect(click.mock.contexts[0]).toBe(
    within(findDialog()).getByLabelText("Batch file and repository list"),
  );
});

test("a click on the row opens it too", () => {
  serveApp();

  fireEvent.click(screen.getByRole("button", { name: "Start a batch from a file…" }));

  expect(findDialog()).toBeTruthy();
});

test("a batch file and its list chosen together start the batch, its row showing once accepted", async () => {
  const socket = opened();

  await choose({ "sweep.toml": BATCH, "repos.txt": "/srv/app\nhttps://github.com/x/y\n" });
  expect(findSaid()).toBe("Batch bug-sweep: 2 repositories, 1 stage.");
  press("Enter");
  const [start] = listStarts(socket);
  receive(socket, {
    type: "batch_changed",
    batch: { name: "bug-sweep", state: "running", spec: SPEC, repos: [] },
  });
  receive(socket, { type: "command_accepted", command_id: start?.command_id });

  expect(start?.payload).toEqual({ type: "start_batch", spec: SPEC });
  expect(screen.queryByRole("dialog", { name: "Start a batch" })).toBeNull();
  expect(
    within(screen.getByRole("dialog", { name: "Workspaces" })).getByRole("button", {
      name: "Batch bug-sweep · running · 0/0 done",
    }),
  ).toBeTruthy();
});

test("a batch file chosen without its list asks for it by name, and takes it chosen next", async () => {
  const socket = opened();

  await choose({ "sweep.toml": BATCH });
  expect(findSaid()).toBe("The batch file names its repository list repos.txt; choose it too.");
  press("Enter");
  expect(listStarts(socket)).toEqual([]);
  await choose({ "repos.txt": "/srv/app\n" });

  expect(findSaid()).toBe("Batch bug-sweep: 1 repository, 1 stage.");
  expect(findButton("Start").disabled).toBe(false);
});

test("a relative entry is refused in the dialog, and nothing is sent", async () => {
  const socket = opened();

  await choose({ "sweep.toml": BATCH, "repos.txt": "../app\n~/lib\n" });
  press("Enter");

  expect(findSaid()).toBe(
    "error: ../app: give an absolute path on the server's host or a URL\n" +
      "error: ~/lib: give an absolute path on the server's host or a URL",
  );
  expect(findButton("Start").disabled).toBe(true);
  expect(listStarts(socket)).toEqual([]);
});

test("the server's invalid refusal shows in the dialog, which stays open", async () => {
  const socket = opened();

  await choose({ "sweep.toml": BATCH, "repos.txt": "/srv/app\n" });
  fireEvent.click(findButton("Start"));
  const [start] = listStarts(socket);
  receive(socket, {
    type: "command_refused",
    command_id: start?.command_id,
    code: "invalid",
    message: "/srv/app isn't a git repository.",
  });

  expect(within(findDialog()).getByRole("alert").textContent).toBe(
    "/srv/app isn't a git repository.",
  );
});

test("starting a batch of a name kept says what the update did, under the picker's list", async () => {
  const socket = opened();

  await choose({ "sweep.toml": BATCH, "repos.txt": "/srv/app\n" });
  press("Enter");
  const [start] = listStarts(socket);
  receive(socket, {
    type: "command_accepted",
    command_id: start?.command_id,
    batch_update: { added: 1, dropped: 0, kept: 2 },
  });

  expect(screen.queryByRole("dialog", { name: "Start a batch" })).toBeNull();
  expect(
    within(screen.getByRole("dialog", { name: "Workspaces" })).getByRole("alert").textContent,
  ).toBe("Updated batch bug-sweep: 1 added, 0 dropped, 2 kept though removed (already started).");
});

test("files dropped on the dialog are chosen", async () => {
  opened();

  await act(async () => {
    fireEvent.drop(findDialog(), {
      dataTransfer: { files: makeFiles({ "sweep.toml": BATCH, "repos.txt": "/srv/app\n" }) },
    });
  });
  fireEvent.dragOver(findDialog());

  expect(findSaid()).toBe("Batch bug-sweep: 1 repository, 1 stage.");
});

test("dragging over and dropping on the dialog keep the browser from opening the files", async () => {
  opened();

  const draggedOver = fireEvent.dragOver(findDialog());
  const dropped = await act(async () =>
    fireEvent.drop(findDialog(), { dataTransfer: { files: makeFiles({ "repos.txt": "" }) } }),
  );

  expect(draggedOver).toBe(false);
  expect(dropped).toBe(false);
});

test("a file that can't be read says why", async () => {
  opened();
  const broken = new File([""], "sweep.toml");
  broken.text = () => Promise.reject(new Error("gone"));

  await act(async () => {
    fireEvent.change(within(findDialog()).getByLabelText("Batch file and repository list"), {
      target: { files: [broken] },
    });
  });

  expect(within(findDialog()).getByRole("alert").textContent).toBe(
    "Can't read the files chosen: Error: gone",
  );
});

test.each([
  ["esc", () => press("Escape")],
  ["Back", () => fireEvent.click(findButton("Back"))],
])("%s goes back to the picker", (_, back) => {
  opened();

  back();

  expect(screen.queryByRole("dialog", { name: "Start a batch" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("a change without files chooses nothing", () => {
  opened();

  fireEvent.change(within(findDialog()).getByLabelText("Batch file and repository list"), {
    target: { files: null },
  });

  expect(findSaid()).toBe(
    "Choose the batch file and the repository list it names, together, or drop them here.",
  );
});

test("an unrelated event keeps the chosen files as read, while choosing more reads them again", async () => {
  const socket = opened();
  await choose({ "sweep.toml": BATCH });
  vi.mocked(readChosen).mockClear();

  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces: [MINE] });

  expect(readChosen).not.toHaveBeenCalled();
  await choose({ "repos.txt": "/srv/app\n" });
  expect(readChosen).toHaveBeenCalledTimes(1);
  expect(findSaid()).toBe("Batch bug-sweep: 1 repository, 1 stage.");
});
