import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import type { WorkspacePicking } from "../control/picker";
import type { SessionPicking } from "../control/sessions";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { event, fakeDeps } from "../testing/fakes";
import { reduceAll } from "../testing/state";
import { Icon } from "../ui/Icon";
import { wordActionsFor } from "../view/nav";
import { App } from "./App";
import { startLink } from "./connect";
import { useNavActions, useNavLists } from "./nav";

vi.mock("../view/nav", async (importActual) => {
  const actual = await importActual<typeof import("../view/nav")>();
  return { ...actual, wordActionsFor: vi.fn(actual.wordActionsFor) };
});
vi.mock("../ui/Icon", async (importActual) => {
  const actual = await importActual<typeof import("../ui/Icon")>();
  return { ...actual, Icon: vi.fn(actual.Icon) };
});

const WELCOME = event(1, { type: "welcome", command_id: "h1", server_version: "1.2" });
/** 12 minutes before the fake clock's time. */
const LAST_ACTIVE = new Date(1_000_000 - 12 * 60_000).toISOString();
const AUTH = {
  id: "s1",
  name: "auth rework",
  active: true,
  state: "idle",
  last_active: LAST_ACTIVE,
};
const OLD = { id: "s2", name: "old", last_active: LAST_ACTIVE };
const LOCKED = { id: "s3", name: "theirs", locked: true };
const DONE = { stage: 1, state: "done", phase: 0, reason: "", workspace_id: null };
const QUEUED = { stage: 0, state: "queued", phase: 0, reason: "", workspace_id: null };
const SWEEP = {
  name: "bug-sweep",
  spec: { name: "bug-sweep" },
  state: "running",
  repos: [
    ...Array.from({ length: 3 }, (_, index) => ({ ...DONE, repo: `/src/d${index}` })),
    ...Array.from({ length: 7 }, (_, index) => ({ ...QUEUED, repo: `/src/q${index}` })),
  ],
};

const CATALOG_PAYLOAD = {
  type: "catalog",
  agents: [],
  lanes: [],
  triggers: [],
  batches: [SWEEP],
  workspaces: [
    { id: "w1", label: "mine", path: "/src/mine", sessions: [AUTH, OLD, LOCKED] },
    { id: "w2", label: "web-app", path: "/src/web", sessions: [] },
  ],
};
const CATALOG = event(2, CATALOG_PAYLOAD);

function counter(): () => string {
  let count = 0;
  return () => {
    count += 1;
    return `c${count}`;
  };
}

function serve() {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  const rendered = render(<App startLink={start} clock={fakes.clock} newId={counter()} />);
  act(() => fakes.sockets.last.open());
  act(() => fakes.sockets.last.receive(WELCOME));
  act(() => fakes.sockets.last.receive(CATALOG));
  return { sockets: fakes.sockets, clock: fakes.clock, unmount: rendered.unmount };
}

type Served = ReturnType<typeof serve>;

function serveSession(): Served {
  const served = serve();
  press({ key: "Enter" });
  press({ key: "Enter" });
  act(() =>
    served.sockets.last.receive(
      event(3, { type: "snapshot", session: { id: "s1", name: "auth rework" } }, "w1"),
    ),
  );
  return served;
}

function press(init: object): void {
  fireEvent.keyDown(document.body, init);
}

function listSent(served: Served, type: string) {
  return served.sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .map((command) => command.payload);
}

function findNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Workspaces and sessions" });
}

function findGroup(title: string): HTMLElement | null {
  return within(findNav()).queryByRole("group", { name: title });
}

function findRow(title: string, name: string): HTMLButtonElement {
  const group = findGroup(title);
  if (group === null) {
    throw new Error(`The nav shows no ${title}.`);
  }
  return within(group).getByRole("button", { name }) as HTMLButtonElement;
}

function chooseFromMenu(name: string, item: string): void {
  fireEvent.click(within(findNav()).getByRole("button", { name: `Actions for ${name}` }));
  fireEvent.click(within(findNav()).getByRole("menuitem", { name: item }));
}

function findMenuItem(name: string, item: string): HTMLButtonElement {
  fireEvent.click(within(findNav()).getByRole("button", { name: `Actions for ${name}` }));
  return within(findNav()).getByRole("menuitem", { name: item }) as HTMLButtonElement;
}

test("before a workspace is open the nav shows Workspaces and Batches and no Sessions", () => {
  serve();

  expect(findGroup("Workspaces")).not.toBeNull();
  expect(findGroup("Batches")).not.toBeNull();
  expect(findGroup("Sessions")).toBeNull();
  expect(within(findNav()).getByTitle("Switch workspace (alt+w)").textContent).toContain(
    "Choose a workspace",
  );
  expect(within(findNav()).queryByRole("button", { name: "New session" })).toBeNull();
});

test("the nav lists the workspace's sessions, the active one marked and the viewed one current", () => {
  serveSession();

  const auth = findRow("Sessions", "auth rework");
  const old = findRow("Sessions", "old");

  expect(auth.textContent).toContain("active");
  expect(auth.getAttribute("aria-current")).toBe("page");
  expect(old.textContent).not.toContain("active");
  expect(old.getAttribute("aria-current")).toBeNull();
  expect(within(findNav()).getByTitle("Switch workspace (alt+w)").textContent).toContain(
    "mine/src/mine",
  );
});

test("a session's row shows how long ago it was active, the active session its pill instead", () => {
  serveSession();

  expect(findRow("Sessions", "old").querySelector(".meta")?.textContent).toBe("12m");
  expect(findRow("Sessions", "auth rework").querySelector(".meta")).toBeNull();
  expect(findRow("Sessions", "theirs").querySelector(".meta")).toBeNull();
});

test("the sessions' ages move on each minute as the clock runs, with nothing else changing", () => {
  const served = serveSession();

  act(() => served.clock.advance(59_999));
  expect(findRow("Sessions", "old").querySelector(".meta")?.textContent).toBe("12m");
  act(() => served.clock.advance(1));
  expect(findRow("Sessions", "old").querySelector(".meta")?.textContent).toBe("13m");
  act(() => served.clock.advance(3 * 60 * 60_000));
  expect(findRow("Sessions", "old").querySelector(".meta")?.textContent).toBe("3h");
});

function makeViewedState(): AppState {
  const events = [
    { kind: "received", envelope: CATALOG, at: 0 },
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    {
      kind: "received",
      envelope: {
        seq: 3,
        session: "s1",
        workspace: "w1",
        payload: { type: "snapshot", session: { id: "s1", name: "auth rework" } },
      },
      at: 0,
    },
  ] as AppEvent[];
  return reduceAll(INITIAL_STATE, ...events);
}

test("the nav's lists are kept, not built again, when a transcript entry arrives", () => {
  const viewed = makeViewedState();
  const { result, rerender } = renderHook((state: AppState) => useNavLists(state), {
    initialProps: viewed,
  });
  const before = result.current;
  const noticed = reduceAll(viewed, {
    kind: "received",
    envelope: {
      seq: 4,
      session: "s1",
      workspace: "w1",
      payload: { type: "notice", message: "hi" },
    },
    at: 0,
  } as AppEvent);

  rerender(noticed);

  expect(noticed.conversation.entries).not.toBe(viewed.conversation.entries);
  expect(result.current).toBe(before);
});

test("the nav's lists are built again when the sessions change", () => {
  const viewed = makeViewedState();
  const { result, rerender } = renderHook((state: AppState) => useNavLists(state), {
    initialProps: viewed,
  });
  const before = result.current;
  const renamed = { ...CATALOG_PAYLOAD.workspaces[0], sessions: [{ ...AUTH, name: "auth" }] };
  const catalog = { ...CATALOG_PAYLOAD, workspaces: [renamed, CATALOG_PAYLOAD.workspaces[1]] };

  rerender(reduceAll(viewed, { kind: "received", envelope: event(4, catalog), at: 0 } as AppEvent));

  expect(result.current).not.toBe(before);
  expect(result.current.sessions?.rows.map((row) => row.name)).toEqual(["auth"]);
});

test("clicking a session in the nav sends what picking it in the session picker sends", () => {
  const nav = serveSession();
  fireEvent.click(findRow("Sessions", "old"));
  const fromNav = listSent(nav, "attach").at(-1);
  nav.unmount();

  const picker = serveSession();
  press({ key: "p", ctrlKey: true });
  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  fireEvent.click(within(dialog).getByRole("button", { name: /^old/ }));

  expect(fromNav).toEqual({ type: "attach", workspace: "w1", session: "s2" });
  expect(listSent(picker, "attach").at(-1)).toEqual(fromNav);
});

test("a session another orbit has open is disabled in the nav and sends nothing", () => {
  const served = serveSession();
  const before = served.sockets.last.commands().length;

  fireEvent.click(findRow("Sessions", "theirs"));

  expect(findRow("Sessions", "theirs").disabled).toBe(true);
  expect(served.sockets.last.commands()).toHaveLength(before);
});

test("a pick in the nav refused says why under the Sessions heading", () => {
  const served = serveSession();
  fireEvent.click(findRow("Sessions", "old"));
  const id = served.sockets.last.commands().at(-1)?.command_id ?? "";

  act(() =>
    served.sockets.last.receive(
      event(4, {
        type: "command_refused",
        command_id: id,
        code: "invalid",
        message: "No such session",
      }),
    ),
  );

  const group = findGroup("Sessions");
  expect(group === null ? null : within(group).getByRole("alert").textContent).toBe(
    "No such session",
  );
  expect(screen.queryByRole("dialog", { name: "Sessions" })).toBeNull();
});

test("Rename in a session's menu opens the session picker's name box on it, and saving renames it", () => {
  const served = serveSession();

  chooseFromMenu("old", "Rename");
  const box = screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement;
  expect(box.value).toBe("old");
  fireEvent.change(box, { target: { value: "older" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(listSent(served, "rename_session")).toEqual([
    { type: "rename_session", session_id: "s2", name: "older" },
  ]);
});

test("Delete in a session's menu asks first, and y deletes it", () => {
  const served = serveSession();

  chooseFromMenu("old", "Delete");
  expect(screen.getByRole("alertdialog", { name: "Delete session" })).toBeTruthy();
  press({ key: "y", code: "KeyY" });

  expect(listSent(served, "delete_session")).toEqual([
    { type: "delete_session", session_id: "s2" },
  ]);
});

test("a session's menu disables what the session picker refuses", () => {
  serveSession();

  expect(findMenuItem("auth rework", "Delete").disabled).toBe(true);
  expect(within(findNav()).getByRole("menuitem", { name: "Rename" })).toHaveProperty(
    "disabled",
    false,
  );
  expect(findMenuItem("theirs", "Rename").disabled).toBe(true);
});

test("New session opens the session picker's name box, and search opens the session picker", () => {
  serveSession();

  fireEvent.click(within(findNav()).getByRole("button", { name: "New session" }));
  expect((screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement).value).toBe(
    "",
  );
  press({ key: "Escape" });
  press({ key: "Escape" });
  fireEvent.click(within(findNav()).getByRole("button", { name: "Search sessions" }));

  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Session name" })).toBeNull();
});

test("clicking another workspace opens its session picker", () => {
  serveSession();

  fireEvent.click(findRow("Workspaces", "web-app"));

  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  expect(
    within(dialog)
      .getAllByRole("button")
      .map((button) => button.textContent),
  ).toEqual(["New session"]);
});

test("a workspace with agents running shows it, with its avatar's initials", () => {
  const served = serveSession();
  act(() =>
    served.sockets.last.receive(
      event(4, {
        type: "agents_changed",
        agents: [{ agent_id: "a1", role: "coder", session: "s9", task_id: "1", workspace: "w2" }],
      }),
    ),
  );

  const row = findRow("Workspaces", "web-app");

  expect(within(row).getByRole("img", { name: "Agents running" })).toBeTruthy();
  expect(row.textContent).toContain("WA");
  expect(within(findRow("Workspaces", "mine")).queryByRole("img")).toBeNull();
});

test("Remove in a workspace's menu asks the workspace picker's remove question", () => {
  serveSession();

  chooseFromMenu("web-app", "Remove");

  expect(screen.getByRole("alertdialog", { name: /web-app/ })).toBeTruthy();
});

test("the switcher opens the workspace picker, and Add a path or URL… the explorer", () => {
  serveSession();

  fireEvent.click(within(findNav()).getByTitle("Switch workspace (alt+w)"));
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  press({ key: "Escape" });
  fireEvent.click(findRow("Workspaces", "Add a path or URL…"));

  expect(screen.getByRole("dialog", { name: "Explorer" })).toBeTruthy();
});

test("a batch's row counts its repositories done and opens its view", () => {
  serveSession();

  const row = findRow("Batches", "bug-sweep 3/10");
  expect(row.textContent).toContain("3/10");
  fireEvent.click(row);

  expect(screen.getByRole("dialog", { name: "Batch" })).toBeTruthy();
});

test("the nav says when there are no batches", () => {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={counter()} />);
  act(() => fakes.sockets.last.open());
  act(() => fakes.sockets.last.receive(WELCOME));

  expect(findGroup("Batches")?.textContent).toContain("No batches yet.");
});

test("a row's menu opens and closes on its button", () => {
  serveSession();
  const more = within(findNav()).getByRole("button", { name: "Actions for old" });

  fireEvent.click(more);
  expect(more.getAttribute("aria-expanded")).toBe("true");
  const items = within(findNav()).getAllByRole("menuitem");
  expect([more, ...items].map((each) => each.tabIndex)).not.toContain(-1);
  fireEvent.click(more);

  expect(more.getAttribute("aria-expanded")).toBe("false");
  expect(within(findNav()).queryByRole("menu")).toBeNull();
});

test("the nav's lists are inert while the workspace picker is open", () => {
  serve();

  expect(findNav().querySelector(".nav-lists")?.hasAttribute("inert")).toBe(true);
});

test("the nav's lists take clicks while nothing covers the page", () => {
  serveSession();

  expect(findNav().querySelector(".nav-lists")?.hasAttribute("inert")).toBe(false);
});

test("the nav's lists are inert while the reports cover the page with no picker open", () => {
  serveSession();

  fireEvent.click(screen.getByRole("button", { name: "Reports" }));
  expect(screen.getByRole("dialog", { name: "Reports" })).toBeTruthy();

  expect(findNav().querySelector(".nav-lists")?.hasAttribute("inert")).toBe(true);
});

function countRowRenders(): { readonly menus: number; readonly batches: number } {
  const batches = vi.mocked(Icon).mock.calls.filter(([props]) => props.name === "BATCH");
  return { menus: vi.mocked(wordActionsFor).mock.calls.length, batches: batches.length };
}

function clearRowRenders(): void {
  vi.mocked(wordActionsFor).mockClear();
  vi.mocked(Icon).mockClear();
}

function receiveOnS1(served: Served, seq: number, payload: object): void {
  act(() => served.sockets.last.receive({ seq, session: "s1", workspace: "w1", payload }));
}

test("no nav row renders again when a transcript entry or a streamed message arrives", () => {
  const served = serveSession();
  clearRowRenders();

  const message = { type: "assistant_message", agent_id: "agent-1", turn_id: "u1", text: "hi" };
  receiveOnS1(served, 4, { type: "notice", message: "hi" });
  receiveOnS1(served, 5, message);
  receiveOnS1(served, 6, { ...message, text: "hi there" });

  expect(countRowRenders()).toEqual({ menus: 0, batches: 0 });
});

test("the nav's rows render again when the sessions change", () => {
  const served = serveSession();
  clearRowRenders();
  const renamed = { ...CATALOG_PAYLOAD.workspaces[0], sessions: [{ ...AUTH, name: "auth" }] };
  const catalog = { ...CATALOG_PAYLOAD, workspaces: [renamed, CATALOG_PAYLOAD.workspaces[1]] };

  act(() => served.sockets.last.receive(event(4, catalog)));

  expect(countRowRenders().menus).toBeGreaterThan(0);
  expect(countRowRenders().batches).toBeGreaterThan(0);
  expect(findRow("Sessions", "auth")).toBeTruthy();
});

function recordActs() {
  const acts: string[] = [];
  const sessions = {
    pickListed: (id: string) => acts.push(`pick ${id}`),
  } as unknown as SessionPicking;
  const workspaces = {
    add: () => acts.push("add"),
    pickBatch: (name: string) => acts.push(`batch ${name}`),
  } as unknown as WorkspacePicking;
  return { acts, sessions, workspaces, close: () => acts.push("close") };
}

test("each nav action closes the drawer and then acts", () => {
  const { acts, sessions, workspaces, close } = recordActs();
  const { result } = renderHook(() => useNavActions(workspaces, sessions, close));

  result.current.onSession("s2");
  result.current.onAdd();
  result.current.onBatch("bug-sweep");

  expect(acts).toEqual(["close", "pick s2", "close", "add", "close", "batch bug-sweep"]);
});

test("the nav's actions stay the same across renders while their controllers and close do", () => {
  const { sessions, workspaces, close } = recordActs();
  const { result, rerender } = renderHook(() => useNavActions(workspaces, sessions, close));
  const before = result.current;

  rerender();

  expect(result.current).toBe(before);
});
