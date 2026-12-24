import { act, fireEvent, screen, within } from "@testing-library/react";
import { receive as receiveFrom, type Socket, serveApp } from "../testing/app";
import { readChosen } from "../view/batchStart";

vi.mock("../view/batchStart", async (importActual) => {
  const actual = await importActual<typeof import("../view/batchStart")>();
  return { ...actual, readChosen: vi.fn(actual.readChosen) };
});

function receive(socket: Socket, payload: object): void {
  receiveFrom(socket, payload, null);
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
  stages: [{ title: "Map", goal: "Map it.", done: "Mapped." }],
};

function press(key: string): void {
  fireEvent.keyDown(document.body, { key });
}

function opened(): Socket {
  const socket = serveApp({ workspaces: [MINE] }).socket;
  press("j");
  press("Enter");
  return socket;
}

function findDialog(): HTMLElement {
  return screen.getByRole("dialog", { name: "Start a batch" });
}

function makeFiles(files: Record<string, string>): File[] {
  return Object.entries(files).map(([name, text]) => new File([text], name));
}

async function choose(files: Record<string, string>): Promise<void> {
  const input = within(findDialog()).getByLabelText("Batch file and repository list");
  await act(async () => {
    fireEvent.change(input, { target: { files: makeFiles(files) } });
  });
}

function findSaid(): string {
  return within(findDialog()).getByRole("status").textContent ?? "";
}

function listStarts(socket: Socket) {
  return socket()
    .commands()
    .filter((command) => command.payload.type === "start_batch");
}

function findButton(name: string): HTMLButtonElement {
  return within(findDialog()).getByRole("button", { name }) as HTMLButtonElement;
}

afterEach(() => {
  vi.restoreAllMocks();
});

test("the highlight drawn on Start a batch from a file… stays on it as a workspace is added above, and enter acts on it", () => {
  const socket = serveApp({ workspaces: [MINE] }).socket;
  press("j");
  const added = { id: "w0", label: "added", path: "/src/added", sessions: [] };
  receive(socket, {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [added, MINE],
  });

  const highlighted = within(screen.getByRole("dialog", { name: "Workspaces" }))
    .getAllByRole("button")
    .filter((button) => button.getAttribute("aria-current") === "true");
  expect(highlighted.map((button) => button.textContent)).toEqual(["Start a batch from a file…"]);
  press("Enter");
  expect(findDialog()).toBeTruthy();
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
  serveApp({ workspaces: [MINE] });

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
    batch: {
      name: "bug-sweep",
      state: "running",
      spec: { ...SPEC, parallel: 4, hub: null },
      repos: [],
    },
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

test("a batch file without a name starts, and the server's naming of the field shows in the dialog", async () => {
  const socket = opened();
  const nameless = BATCH.replace('name = "bug-sweep"\n', "");

  await choose({ "sweep.toml": nameless, "repos.txt": "/srv/app\n" });
  expect(findSaid()).toBe("1 repository, 1 stage.");
  fireEvent.click(findButton("Start"));
  const [start] = listStarts(socket);
  receive(socket, {
    type: "command_refused",
    command_id: start?.command_id,
    code: "invalid",
    message: "spec.name: Field required",
  });

  expect(start?.payload).toEqual({
    type: "start_batch",
    spec: { repos: ["/srv/app"], stages: SPEC.stages },
  });
  expect(within(findDialog()).getByRole("alert").textContent).toBe("spec.name: Field required");
  expect(findSaid()).toBe("1 repository, 1 stage.");
  expect(findButton("Start").disabled).toBe(false);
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
