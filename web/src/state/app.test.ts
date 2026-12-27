import type { LinkState } from "../link/state";
import type {
  BatchSummary,
  ContractChanged,
  DirectoryListing,
  EventEnvelope,
  HabitatChanged,
  HabitatProgress,
  PairChanged,
  PeerMessageSent,
  ScenarioChanged,
  TaskState,
} from "../protocol";
import { PICKER_OPENED } from "../testing/picker";
import { receive, reduceAll } from "../testing/state";
import { role, SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";
import type { PromptFile } from "../view/attachments";
import { findMark } from "../view/browsing";
import {
  type Confirm,
  confirmDeleteBatch,
  confirmDeleteSession,
  confirmReset,
  confirmStopNow,
} from "../view/confirm";
import type { FlowFilter } from "../view/flow/filters";
import { NO_PAGING } from "../view/history";
import { describeRow } from "../view/nav";
import { pickerRows } from "../view/sessions";
import {
  type AppEvent,
  type AppState,
  canOpenReports,
  findBanners,
  findHeld,
  findHeldShow,
  findLostSince,
  findPaging,
  INITIAL_STATE,
  isPageOpen,
  isPicking,
  isWorkspaceShown,
  listPickerKeys,
  listPickerRows,
  listSessionRows,
  listTabs,
  listUnfilledRoles,
  reduce,
} from "./app";
import { openBatchView } from "./batches";
import { type Entry, MAX_ENTRIES } from "./conversation";
import { drawFlow, isFlowMoving, readFlowSource } from "./flow-view";
import { NOWHERE } from "./place";
import { openReports, REPORTS_CLOSED } from "./reports";

const URL = "wss://cp/";
const CONNECTED: LinkState = { kind: "connected", url: URL };
const RECONNECTING: LinkState = { kind: "reconnecting", url: URL, since: 7 };
const STOPPED: LinkState = { kind: "stopped", url: URL };
const UNADDRESSED = { session: null, workspace: null };
const ARCHITECT = {
  name: "architect",
  label: "Architect",
  conversational: true,
  lane: "architect",
};

test("Welcome gives the server's version and the Catalog its workspaces", () => {
  const state = reduceAll(
    INITIAL_STATE,
    receive({ type: "welcome", command_id: "h", server_version: "1.0" }, UNADDRESSED),
    receive(
      {
        type: "catalog",
        agents: [],
        lanes: [],
        triggers: [],
        workspaces: [
          {
            id: "w1",
            label: "one",
            path: "/src/one",
            read_only: true,
            managed: true,
            sessions: [],
            agents: [ARCHITECT],
            mapped_skills: ["python"],
          },
          { id: "w2", label: "two", sessions: [] },
        ],
      },
      UNADDRESSED,
    ),
    receive({ type: "notice", text: "ignored" }, UNADDRESSED),
  );

  expect(state.serverVersion).toBe("1.0");
  expect(state.workspaces).toEqual([
    {
      id: "w1",
      label: "one",
      path: "/src/one",
      readOnly: true,
      managed: true,
      sessions: [],
      agents: [ARCHITECT],
      mappedSkills: ["python"],
    },
    {
      id: "w2",
      label: "two",
      path: null,
      readOnly: false,
      managed: false,
      sessions: [],
      agents: [],
      mappedSkills: [],
    },
  ]);
});

test("the link's state is kept", () => {
  expect(reduceAll(INITIAL_STATE, { kind: "linkChanged", state: CONNECTED }).link).toEqual(
    CONNECTED,
  );
});

test("a stopped control plane asks at once, and keeps asking while reconnecting", () => {
  const state = reduceAll(
    INITIAL_STATE,
    { kind: "linkChanged", state: STOPPED },
    { kind: "linkChanged", state: RECONNECTING },
  );

  expect(state.asking).toBe("stopped");
});

test("a link down long enough asks whether it's lost, unless something's asked", () => {
  const lost = reduceAll(
    INITIAL_STATE,
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
  );
  const stopped = reduceAll(
    INITIAL_STATE,
    { kind: "linkChanged", state: STOPPED },
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
  );

  expect(lost.asking).toBe("lost");
  expect(stopped.asking).toBe("stopped");
  expect(
    reduceAll(
      INITIAL_STATE,
      { kind: "linkChanged", state: STOPPED },
      { kind: "linkChanged", state: STOPPED },
    ).asking,
  ).toBe("stopped");
});

test("a stop while asking whether the link's lost keeps asking that", () => {
  const state = reduceAll(
    INITIAL_STATE,
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
    { kind: "linkChanged", state: STOPPED },
  );

  expect(state.asking).toBe("lost");
});

test("being due to ask changes nothing once connected", () => {
  expect(
    reduceAll(INITIAL_STATE, { kind: "linkChanged", state: CONNECTED }, { kind: "lostDue" }).asking,
  ).toBe("nothing");
});

test("connecting again stops asking, and so does keeping trying", () => {
  const down = [{ kind: "linkChanged", state: RECONNECTING }, { kind: "lostDue" }] as const;

  expect(reduceAll(INITIAL_STATE, ...down, { kind: "linkChanged", state: CONNECTED }).asking).toBe(
    "nothing",
  );
  expect(reduceAll(INITIAL_STATE, ...down, { kind: "keptTrying" }).asking).toBe("nothing");
});

test("disconnecting shows the disconnected page, and reconnecting starts afresh", () => {
  const disconnected = reduceAll(
    INITIAL_STATE,
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
    { kind: "disconnected" },
  );
  const reconnected = reduce(disconnected, { kind: "reconnected" });

  expect(disconnected.page).toBe("disconnected");
  expect(disconnected.asking).toBe("nothing");
  expect(reconnected).toEqual({ ...INITIAL_STATE, generation: 1 });
});

test("the link counts as lost since it went down only while the app is live", () => {
  const down = reduceAll(INITIAL_STATE, { kind: "linkChanged", state: RECONNECTING });

  expect(findLostSince(down)).toBe(7);
  expect(findLostSince(reduce(down, { kind: "disconnected" }))).toBeNull();
  expect(
    findLostSince(reduceAll(INITIAL_STATE, { kind: "linkChanged", state: CONNECTED })),
  ).toBeNull();
});

const ATTACH = { type: "attach" as const, workspace: "w2", session: "s2" };

function catalog(...ids: string[]): AppEvent {
  return receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: ids.map((id) => ({
        id,
        label: id,
        sessions: [{ id: `s${id.slice(1)}`, name: `session ${id}`, active: true, state: "idle" }],
      })),
    },
    UNADDRESSED,
  );
}

function snapshot(id: string, workspace: string | null = null): AppEvent {
  return {
    kind: "received",
    envelope: { seq: 3, workspace, payload: { type: "snapshot", session: { id, name: id } } },
    at: 0,
  } as AppEvent;
}

const ON_W2 = [
  catalog("w1", "w2"),
  { kind: "attachSent", attach: ATTACH },
  snapshot("s2"),
] as const;

test("the viewing mark is none on no workspace, or viewing the active session", () => {
  expect(findBanners(INITIAL_STATE)).toEqual([]);
  expect(findBanners(reduceAll(INITIAL_STATE, ...ON_W2))).toEqual([]);
});

test("the banners over the composer show the link only while it's retried", () => {
  const reconnecting: LinkState = { kind: "reconnecting", url: URL, since: 0 };

  expect(findBanners({ ...INITIAL_STATE, link: CONNECTED })).toEqual([]);
  expect(findBanners({ ...INITIAL_STATE, link: reconnecting })).toEqual([
    { kind: "link", text: `Reconnecting to ${URL}…` },
  ]);
});

test("the first catalog opens the picker, the first row highlighted", () => {
  expect(reduceAll(INITIAL_STATE, catalog("w1", "w2")).picker).toEqual({
    kind: "open",
    highlighted: 0,
    note: null,
    explorer: { kind: "closed" },
    adding: { kind: "nothing" },
    removing: { kind: "nothing" },
    batch: { kind: "closed" },
    starting: { kind: "closed" },
  });
});

test("the picker's highlight moves within its rows, the last adding a path or URL", () => {
  const down = reduceAll(
    INITIAL_STATE,
    catalog("w1", "w2"),
    ...Array(4).fill({ kind: "pickerMoved", by: 1 }),
  );

  expect(down.picker).toMatchObject({ highlighted: 3 });
  expect(reduce(down, { kind: "pickerMoved", by: -5 }).picker).toMatchObject({ highlighted: 0 });
});

test("highlighting a row of the picker puts the highlight on it, within its rows", () => {
  const two = reduceAll(INITIAL_STATE, catalog("w1", "w2"), {
    kind: "pickerHighlighted",
    index: 1,
  });

  expect(two.picker).toMatchObject({ highlighted: 1 });
  expect(reduce(two, { kind: "pickerHighlighted", index: 5 }).picker).toMatchObject({
    highlighted: 3,
  });
});

test("a catalog with fewer workspaces keeps the highlight where it was, on a row", () => {
  const state = reduceAll(
    INITIAL_STATE,
    catalog("w1", "w2"),
    { kind: "pickerMoved", by: 1 },
    catalog("w1"),
  );

  expect(state.picker).toMatchObject({ highlighted: 1 });
});

function receiveCatalogWithBatch(...ids: string[]): AppEvent {
  return receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      batches: [BATCH],
      workspaces: ids.map((id) => ({ id, label: id, sessions: [] })),
    },
    UNADDRESSED,
  );
}

test("the picker's keys are its described rows' keys in order, the start row's included", () => {
  const state = reduceAll(INITIAL_STATE, receiveCatalogWithBatch("w1", "w2"));
  const described = listPickerRows(state).map((row) => describeRow(row, state.agents).key);

  expect(listPickerKeys(state)).toEqual(["w1", "w2", "batch bug-sweep", "start"]);
  expect(listPickerKeys(state)).toEqual(described.slice(0, -1));
});

test.each([
  ["the batch row", 1],
  ["the start row", 2],
])("a workspace added above %s keeps the highlight on it", (_, index) => {
  const state = reduceAll(
    INITIAL_STATE,
    receiveCatalogWithBatch("w1"),
    { kind: "pickerHighlighted", index },
    receiveCatalogWithBatch("w0", "w1"),
  );

  expect(state.picker).toMatchObject({ highlighted: index + 1 });
});

test("the snapshot answering the Attach sent closes the picker, on its workspace", () => {
  const state = reduceAll(INITIAL_STATE, ...ON_W2);

  expect(state.picker).toEqual({ kind: "closed" });
  expect(state.place).toEqual({
    workspace: "w2",
    session: "s2",
    sessionName: "s2",
    attaching: null,
    starting: null,
  });
});

test("the strip follows the state's triggers and its workspace's roles, with no step between", () => {
  const state = reduceAll(INITIAL_STATE, ...ON_W2);
  const labels = (shown: AppState) => listTabs(shown).map((tab) => tab.name);
  const triggered = { ...state, triggers: SHIPPED_TRIGGERS };
  const designer = [role("designer", true, "d")];
  const workspaces = state.workspaces.map((each) =>
    each.id === "w2" ? { ...each, agents: designer } : each,
  );

  expect(labels(state)).not.toContain("review");
  expect(labels(triggered)).toContain("review");
  expect(labels({ ...state, workspaces })).toContain("designer");
});

test("the strip on no workspace pins the built-in roles", () => {
  expect(listTabs(INITIAL_STATE).map((tab) => tab.name)).toEqual([
    "All",
    "planner",
    "experimenter",
    "coder",
    "reviewer",
  ]);
});

test("a snapshot answering nothing sent leaves the picker as it is", () => {
  expect(reduceAll(INITIAL_STATE, catalog("w1"), snapshot("s1", "w1")).picker.kind).toBe("open");
});

test("closing the picker is refused while the app is on no workspace", () => {
  expect(reduceAll(INITIAL_STATE, catalog("w1"), { kind: "pickerClosed" }).picker.kind).toBe(
    "open",
  );
  expect(
    reduceAll(INITIAL_STATE, ...ON_W2, { kind: "pickerOpened" }, { kind: "pickerClosed" }).picker
      .kind,
  ).toBe("closed");
});

test("opening the picker shown already keeps its highlight", () => {
  const state = reduceAll(
    INITIAL_STATE,
    catalog("w1", "w2"),
    { kind: "pickerMoved", by: 1 },
    { kind: "pickerOpened" },
  );

  expect(state.picker).toMatchObject({ highlighted: 1 });
});

test("sending an Attach clears the note under the workspace picker's list", () => {
  const noted = reduceAll(INITIAL_STATE, catalog("w1"), { kind: "pickerNoted", note: "No stream" });

  expect(noted.picker).toMatchObject({ note: "No stream" });
  expect(reduce(noted, { kind: "attachSent", attach: ATTACH }).picker).toMatchObject({
    note: null,
  });
});

test("a refusal before a workspace is open shows under the workspace list, not the conversation", () => {
  const shown = reduceAll(INITIAL_STATE, catalog("w1"), {
    kind: "refusalShown",
    message: "No stream",
  });

  expect(shown.picker).toMatchObject({ note: "No stream" });
  expect(shown.conversation.entries).toEqual([]);
});

test("a refusal with a workspace open shows in the conversation, not under the list", () => {
  const shown = reduceAll(INITIAL_STATE, ...ON_W2, { kind: "refusalShown", message: "No stream" });

  expect(shown.conversation.entries.map(({ text, kind }) => [text, kind])).toEqual([
    ["No stream", "error"],
  ]);
  expect(shown.picker).toEqual({ kind: "closed" });
});

const OPENED_W2 = [catalog("w1", "w2"), { kind: "sessionsOpened", workspace: "w2" }] as const;

test("a refusal on the session picker before a workspace is open shows under its list", () => {
  const shown = reduceAll(INITIAL_STATE, ...OPENED_W2, {
    kind: "refusalShown",
    message: "No stream",
  });

  expect(shown.sessions).toMatchObject({ kind: "open", workspace: "w2", note: "No stream" });
  expect(shown.conversation.entries).toEqual([]);
});

test("a refusal while a batch session's Attach awaits its answer shows as a warning toast", () => {
  const shown = reduceAll(
    INITIAL_STATE,
    catalog("w1", "w2"),
    { kind: "batchAttached", attach: ATTACH },
    { kind: "refusalShown", message: "No stream" },
  );

  expect(shown.toasts.shown).toEqual([{ id: 1, message: "No stream", severity: "warning" }]);
  expect(shown.place).toEqual(
    reduceAll(INITIAL_STATE, catalog("w1", "w2"), { kind: "batchAttached", attach: ATTACH }).place,
  );
  expect(shown.conversation.entries).toEqual([]);
});

test("opening a workspace's session picker closes the workspace picker, at startup", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2);

  expect(state.picker).toEqual({ kind: "closed" });
  expect(state.sessions).toEqual({
    kind: "open",
    workspace: "w2",
    startup: true,
    highlighted: 0,
    note: null,
    box: { kind: "list" },
  });
});

const VIEWING_W2 = reduceAll(INITIAL_STATE, ...ON_W2);
const WORKSPACE_PICKER = reduceAll(INITIAL_STATE, ...ON_W2, { kind: "pickerOpened" }).picker;
const SESSION_PICKER = reduceAll(INITIAL_STATE, ...OPENED_W2).sessions;
const WELCOMED_W2 = { ...VIEWING_W2, serverVersion: "1.0" };

test.each<[string, AppState, boolean]>([
  ["neither picker", VIEWING_W2, false],
  ["the workspace picker", { ...VIEWING_W2, picker: WORKSPACE_PICKER }, true],
  ["a session picker", { ...VIEWING_W2, sessions: SESSION_PICKER }, true],
  ["both pickers", { ...VIEWING_W2, picker: WORKSPACE_PICKER, sessions: SESSION_PICKER }, true],
])("with %s open, picking is %s", (_open, state, picking) => {
  expect(isPicking(state)).toBe(picking);
});

test.each<[string, boolean, AppState]>([
  ["welcomed, on a workspace", true, WELCOMED_W2],
  ["with no server version", false, VIEWING_W2],
  ["on no workspace", false, { ...WELCOMED_W2, place: NOWHERE }],
  ["neither", false, INITIAL_STATE],
])("%s, the centre shows a workspace's session: %s", (_when, shown, state) => {
  expect(isWorkspaceShown(state)).toBe(shown);
});

test.each<[string, boolean, AppState]>([
  ["viewing a session with nothing over it", true, VIEWING_W2],
  ["with no session viewed", false, { ...VIEWING_W2, place: NOWHERE }],
  ["with the session picker open", false, { ...VIEWING_W2, sessions: SESSION_PICKER }],
  ["with the workspace picker open", false, { ...VIEWING_W2, picker: WORKSPACE_PICKER }],
  ["under a confirm", false, { ...VIEWING_W2, confirm: confirmReset("planner") }],
  ["with the reports open", false, { ...VIEWING_W2, reports: openReports(REPORTS_CLOSED) }],
])("%s, the page takes actions and the reports may open: %s", (_when, open, state) => {
  expect(isPageOpen(state)).toBe(open);
  expect(canOpenReports(state)).toBe(open);
});

test("the session picker opened once the app views a session isn't at startup", () => {
  expect(
    reduceAll(INITIAL_STATE, ...ON_W2, { kind: "sessionsOpened", workspace: "w2" }).sessions,
  ).toMatchObject({
    startup: false,
  });
});

test("opening the session picker shown already keeps its highlight", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsMoved", by: 1 },
    { kind: "sessionsOpened", workspace: "w2" },
  );

  expect(state.sessions).toMatchObject({ highlighted: 1 });
});

test("the session picker's highlight moves within its sessions and New session", () => {
  const down = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    ...Array(3).fill({ kind: "sessionsMoved", by: 1 }),
  );

  expect(down.sessions).toMatchObject({ highlighted: 1 });
  expect(reduce(down, { kind: "sessionsMoved", by: -5 }).sessions).toMatchObject({
    highlighted: 0,
  });
});

test("highlighting a row of the session picker puts the highlight on it, within its rows", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2, { kind: "sessionsHighlighted", index: 1 });

  expect(state.sessions).toMatchObject({ highlighted: 1 });
  expect(reduce(state, { kind: "sessionsHighlighted", index: -1 }).sessions).toMatchObject({
    highlighted: 0,
  });
});

test("the session picker's events change nothing while it's closed", () => {
  const closed = reduceAll(INITIAL_STATE, catalog("w1"));

  for (const event of [
    { kind: "sessionsMoved", by: 1 },
    { kind: "sessionsHighlighted", index: 1 },
    { kind: "sessionsBack" },
    { kind: "namingStarted" },
    { kind: "nameTyped", text: "x" },
    { kind: "renameStarted", session: "s2", name: "old" },
    { kind: "changeRefused", workspace: "w2", why: "busy" },
  ] as const) {
    expect(reduce(closed, event)).toEqual(closed);
  }
  expect(reduce(closed, { kind: "sessionsHighlighted", index: 1 })).toBe(closed);
});

test("naming a session shows the name typed, and going back leaves the name box", () => {
  const typed = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "namingStarted" },
    { kind: "nameTyped", text: "auth" },
  );

  expect(typed.sessions).toMatchObject({ box: { kind: "naming", text: "auth" } });
  expect(reduce(typed, { kind: "sessionsBack" }).sessions).toMatchObject({
    kind: "open",
    box: { kind: "list" },
  });
});

test("renaming a session shows the name box from its name, clearing the note, and back leaves it", () => {
  const renaming = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "changeRefused", workspace: "w2", why: "busy" },
    { kind: "renameStarted", session: "s2", name: "drafts" },
  );

  expect(renaming.sessions).toMatchObject({
    note: null,
    box: { kind: "renaming", session: "s2", text: "drafts" },
  });
  expect(reduce(renaming, { kind: "sessionsBack" }).sessions).toMatchObject({
    box: { kind: "list" },
  });
});

test("typing while renaming changes the new name, keeping the session renamed", () => {
  const typed = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "renameStarted", session: "s2", name: "drafts" },
    { kind: "nameTyped", text: "notes" },
  );

  expect(typed.sessions).toMatchObject({
    box: { kind: "renaming", session: "s2", text: "notes" },
  });
});

test("typing over the list, with no name box, changes nothing", () => {
  const shown = reduceAll(INITIAL_STATE, ...OPENED_W2);

  expect(reduce(shown, { kind: "nameTyped", text: "x" })).toBe(shown);
});

test("asking to delete a session opens the confirmation, clearing the note, keeping the list", () => {
  const confirm = confirmDeleteSession("drafts", "s2", { workspace: "w2", session: null });
  const asking = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "changeRefused", workspace: "w2", why: "busy" },
    { kind: "confirmOpened", confirm },
  );

  expect(asking.confirm).toEqual(confirm);
  expect(asking.sessions).toMatchObject({ note: null, box: { kind: "list" } });
});

test("a refusal while renaming leaves the name box for the list", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "renameStarted", session: "s2", name: "drafts" },
    { kind: "pickRefused", workspace: "w2", startup: true, why: "busy" },
  );

  expect(state.sessions).toMatchObject({ note: "busy", box: { kind: "list" } });
});

test("a rename or delete refused shows under the list of the session picker it was sent from", () => {
  const refused = reduceAll(INITIAL_STATE, ...OPENED_W2, {
    kind: "changeRefused",
    workspace: "w2",
    why: "busy",
  });
  const elsewhere = reduceAll(INITIAL_STATE, ...OPENED_W2, {
    kind: "changeRefused",
    workspace: "w1",
    why: "busy",
  });

  expect(refused.sessions).toMatchObject({ note: "busy" });
  expect(elsewhere.sessions).toMatchObject({ note: null });
});

test("going back at startup returns to the workspace picker", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2, { kind: "sessionsBack" });

  expect(state.sessions).toEqual({ kind: "closed" });
  expect(state.picker.kind).toBe("open");
});

test("going back once the app views a session closes the session picker", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...ON_W2,
    { kind: "sessionsOpened", workspace: "w2" },
    { kind: "sessionsBack" },
  );

  expect(state.sessions).toEqual({ kind: "closed" });
  expect(state.picker).toEqual({ kind: "closed" });
});

test("a refused pick opens the session picker again, saying why", () => {
  const refused = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsClosed" },
    { kind: "attachSent", attach: ATTACH },
    { kind: "pickRefused", workspace: "w2", startup: true, why: "No such session" },
  );

  expect(refused.sessions).toMatchObject({
    workspace: "w2",
    startup: true,
    note: "No such session",
  });
  expect(refused.place.attaching).toBeNull();
});

const STARTING_W2 = [
  ...OPENED_W2,
  { kind: "sessionsClosed" },
  { kind: "startSent", workspace: "w2" },
] as const;

test("a NewSession sent awaits its session's snapshot on its workspace", () => {
  expect(reduceAll(INITIAL_STATE, ...STARTING_W2).place.starting).toBe("w2");
});

test("a catalog while a NewSession is awaited leaves the workspace picker closed", () => {
  const state = reduceAll(INITIAL_STATE, ...STARTING_W2, catalog("w1", "w2"));

  expect(state.picker).toEqual({ kind: "closed" });
  expect(state.place.starting).toBe("w2");
});

test("the snapshot answering a NewSession closes the pickers and awaits nothing", () => {
  const state = reduceAll(INITIAL_STATE, ...STARTING_W2, catalog("w1", "w2"), snapshot("s9"));

  expect(state.picker).toEqual({ kind: "closed" });
  expect(state.sessions).toEqual({ kind: "closed" });
  expect(state.place).toMatchObject({ workspace: "w2", session: "s9", starting: null });
});

test("a catalog after the link dropped while a NewSession was awaited opens the workspace picker", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...STARTING_W2,
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "linkChanged", state: CONNECTED },
    catalog("w1", "w2"),
  );

  expect(state.place.starting).toBeNull();
  expect(state.picker).toMatchObject({ kind: "open" });
});

test("an Attach awaited across a reconnect is still awaited, its catalog opening no picker", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsClosed" },
    { kind: "attachSent", attach: ATTACH },
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "linkChanged", state: CONNECTED },
    catalog("w1", "w2"),
  );

  expect(state.place.attaching).toEqual(ATTACH);
  expect(state.picker).toEqual({ kind: "closed" });
});

test("a refused NewSession opens the session picker again and awaits nothing", () => {
  const state = reduceAll(INITIAL_STATE, ...STARTING_W2, {
    kind: "pickRefused",
    workspace: "w2",
    startup: true,
    why: "busy",
  });

  expect(state.sessions).toMatchObject({ workspace: "w2", note: "busy" });
  expect(state.place.starting).toBeNull();
});

test("a refusal while the session picker is open there keeps its highlight", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsMoved", by: 1 },
    { kind: "namingStarted" },
    { kind: "pickRefused", workspace: "w2", startup: true, why: "busy" },
  );

  expect(state.sessions).toMatchObject({ highlighted: 1, note: "busy", box: { kind: "list" } });
});

test("the snapshot answering the Attach sent closes the session picker", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "attachSent", attach: ATTACH },
    snapshot("s2"),
  );

  expect(state.sessions).toEqual({ kind: "closed" });
});

test("a catalog without the session picker's workspace closes it, opening the workspace picker", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2, catalog("w1"));

  expect(state.sessions).toEqual({ kind: "closed" });
  expect(state.picker.kind).toBe("open");
});

test("a catalog still listing the session picker's workspace keeps it open on that workspace", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2, catalog("w1", "w2"));

  expect(state.sessions).toMatchObject({ kind: "open", workspace: "w2" });
});

test("a catalog keeps the session picker's highlight within its rows", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsMoved", by: 1 },
    catalog("w2"),
  );

  expect(state.sessions).toMatchObject({ highlighted: 1 });
});

function sessionsCatalog(...others: string[]): AppEvent {
  return receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "w1",
          sessions: [
            { id: "s1", name: "main", active: true, state: "idle" },
            ...others.map((id) => ({ id, name: id })),
          ],
        },
      ],
    },
    UNADDRESSED,
  );
}

const OPENED_W1 = [
  sessionsCatalog("s2", "s3"),
  { kind: "sessionsOpened", workspace: "w1" },
] as const;

test("the session picker's rows list its active session first, then the others, then New session", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W1);
  const picker = state.sessions;
  if (picker.kind === "closed") {
    throw new Error("the session picker is closed");
  }

  const { sessions, viewing, rows } = listSessionRows(state, picker);

  expect(sessions.map((summary) => summary.id)).toEqual(["s1", "s2", "s3"]);
  expect(viewing).toEqual({ workspace: "w1", attached: "s1", joined: false });
  expect(rows).toEqual(pickerRows(sessions, viewing, true));
  expect(rows.map((row) => (row.kind === "session" ? row.summary.id : "new"))).toEqual([
    "s1",
    "s2",
    "s3",
    "new",
  ]);
});

test("a catalog reordering the sessions keeps the highlight on its session", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W1,
    { kind: "sessionsMoved", by: 1 },
    sessionsCatalog("s3", "s2"),
  );

  expect(state.sessions).toMatchObject({ highlighted: 2 });
});

test("a catalog without the highlighted session keeps the highlight where it was", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W1,
    { kind: "sessionsMoved", by: 2 },
    sessionsCatalog("s2"),
  );

  expect(state.sessions).toMatchObject({ highlighted: 1 });
});

test("a catalog adding a session keeps the highlight on New session", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W1,
    { kind: "sessionsMoved", by: 3 },
    sessionsCatalog("s2", "s3", "s4"),
  );

  expect(state.sessions).toMatchObject({ highlighted: 4 });
});

test("another session made active keeps the highlight on its session as it moves", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W1,
    { kind: "sessionsMoved", by: 2 },
    receive(
      { type: "session_state_changed", session: "s1", active: false, state: "idle" },
      UNADDRESSED,
    ),
    receive(
      { type: "session_state_changed", session: "s3", active: true, state: "idle" },
      UNADDRESSED,
    ),
  );

  expect(state.sessions).toMatchObject({ highlighted: 0 });
});

test("a catalog while an Attach is awaited leaves the workspace picker closed", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...OPENED_W2,
    { kind: "sessionsClosed" },
    { kind: "attachSent", attach: ATTACH },
    catalog("w1", "w2"),
  );

  expect(state.picker).toEqual({ kind: "closed" });
});

test("opening the workspace picker closes the session picker", () => {
  const state = reduceAll(INITIAL_STATE, ...OPENED_W2, { kind: "pickerOpened" });

  expect(state.sessions).toEqual({ kind: "closed" });
  expect(state.picker.kind).toBe("open");
});

test("notes and moves change nothing while the picker is closed", () => {
  const on = reduceAll(INITIAL_STATE, ...ON_W2);

  expect(reduce(on, { kind: "pickerNoted", note: "x" }).picker).toEqual({ kind: "closed" });
  expect(reduce(on, { kind: "pickerMoved", by: 1 }).picker).toEqual({ kind: "closed" });
  expect(reduce(on, { kind: "pickerHighlighted", index: 1 })).toBe(on);
  expect(reduce(on, { kind: "attachSent", attach: ATTACH }).picker).toEqual({ kind: "closed" });
});

test("a catalog without the workspace the app is on reopens the picker", () => {
  const state = reduceAll(INITIAL_STATE, ...ON_W2, catalog("w1"));

  expect(state.place.workspace).toBeNull();
  expect(state.picker.kind).toBe("open");
});

test("AgentsChanged gives the agents running, and SessionStateChanged a session's state", () => {
  const agents = [{ agent_id: "a", role: "coder", session: "s1", task_id: "t", workspace: "w1" }];
  const state = reduceAll(
    INITIAL_STATE,
    catalog("w1"),
    receive({ type: "agents_changed", agents }, UNADDRESSED),
    receive(
      {
        type: "session_state_changed",
        session: "s1",
        active: true,
        state: "running",
        viewers: 1,
      },
      UNADDRESSED,
    ),
  );

  expect(state.agents).toEqual(agents);
  expect(state.workspaces[0]?.sessions[0]?.state).toBe("running");
});

test("asking to remove a workspace holds it over the picker until it's answered", () => {
  const listed = reduceAll(INITIAL_STATE, catalog("w1", "w2"));
  const workspace = listed.workspaces[1];
  if (workspace === undefined) {
    throw new Error("w2 isn't listed.");
  }
  const asking = reduce(listed, { kind: "removeAsked", workspace });

  expect(asking.picker).toMatchObject({ removing: { kind: "asking", workspace } });
  expect(reduce(asking, { kind: "removeAnswered" }).picker).toMatchObject({
    removing: { kind: "nothing" },
  });
});

test("a removal asked or answered while the picker is closed changes nothing", () => {
  const on = reduceAll(INITIAL_STATE, ...ON_W2);
  const workspace = on.workspaces[0];
  if (workspace === undefined) {
    throw new Error("w1 isn't listed.");
  }

  expect(reduce(on, { kind: "removeAsked", workspace }).picker).toEqual({ kind: "closed" });
  expect(reduce(on, { kind: "removeAnswered" }).picker).toEqual({ kind: "closed" });
});

test("a null note clears the note under the picker's list", () => {
  const noted = reduceAll(INITIAL_STATE, catalog("w1"), { kind: "pickerNoted", note: "busy" });

  expect(reduce(noted, { kind: "pickerNoted", note: null }).picker).toMatchObject({ note: null });
});

test("removing the workspace the app is on leaves the picker open, where esc closes nothing", () => {
  const removed = reduceAll(INITIAL_STATE, ...ON_W2, { kind: "pickerOpened" }, catalog("w1"));

  expect(removed.place.workspace).toBeNull();
  expect(reduce(removed, { kind: "pickerClosed" }).picker.kind).toBe("open");
});

test("a catalog still listing the workspace the app is on leaves the picker closed", () => {
  expect(reduceAll(INITIAL_STATE, ...ON_W2, catalog("w1", "w2")).picker).toEqual({
    kind: "closed",
  });
});

test("collapsing an entry the conversation doesn't hold changes nothing", () => {
  expect(reduceAll(INITIAL_STATE, { kind: "entryToggled", id: 9 })).toBe(INITIAL_STATE);
});

function spentSnapshot(id: string, usage: object): AppEvent {
  const session = { id, name: id, usage };
  return {
    kind: "received",
    envelope: { seq: 3, workspace: "w2", payload: { type: "snapshot", session } },
    at: 0,
  } as AppEvent;
}

function finishTurn(session: string, extra: object = {}): AppEvent {
  const payload = { type: "turn_finished", agent_id: null, turn_id: "t1", reason: "completed" };
  return {
    kind: "received",
    envelope: { seq: 9, session, workspace: "w2", payload: { ...payload, ...extra } },
    at: 0,
  } as AppEvent;
}

const SPENT_S2 = [...ON_W2.slice(0, 2), spentSnapshot("s2", { cost_usd: 1 })] as const;

test("the session's spending starts from what its snapshot says it saved", () => {
  expect(reduceAll(INITIAL_STATE, ...SPENT_S2).conversation.spent).toEqual({ cost_usd: 1 });
  expect(reduceAll(INITIAL_STATE, ...ON_W2).conversation.spent).toEqual({});
});

test("a turn of the session viewed that finishes with usage adds it to the session's spending", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...SPENT_S2,
    finishTurn("s2", { usage: { cost_usd: 0.25 } }),
  );

  expect(state.conversation.spent).toMatchObject({ cost_usd: 1.25 });
});

test("a turn that finishes without usage leaves the session's spending as it was", () => {
  const before = reduceAll(INITIAL_STATE, ...SPENT_S2);
  const state = reduce(before, finishTurn("s2", { usage: null }));

  expect(state.conversation.spent).toBe(before.conversation.spent);
});

test("a turn of another session leaves the session's spending as it was", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...SPENT_S2,
    finishTurn("s9", { usage: { cost_usd: 0.25 } }),
  );

  expect(state.conversation.spent).toEqual({ cost_usd: 1 });
});

test("attaching another session starts its spending afresh from what that session saved", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...SPENT_S2,
    finishTurn("s2", { usage: { cost_usd: 0.25 } }),
    spentSnapshot("s3", { cost_usd: 0.4 }),
  );

  expect(state.conversation.spent).toEqual({ cost_usd: 0.4 });
});

function enveloped(first: number, payloads: readonly object[]): object[] {
  return payloads.map((payload, index) => ({
    seq: first + index,
    session: "s2",
    workspace: "w2",
    payload,
  }));
}

function prompts(count: number): object[] {
  return Array.from({ length: count }, (_, index) => ({
    type: "message_sent",
    agent: "planner",
    text: `prompt ${index}`,
  }));
}

const FULL_W2 = [
  catalog("w1", "w2"),
  { kind: "attachSent", attach: ATTACH },
  {
    kind: "received",
    envelope: {
      seq: MAX_ENTRIES + 1,
      payload: {
        type: "snapshot",
        session: { id: "s2", name: "s2" },
        transcript: enveloped(1, prompts(MAX_ENTRIES)),
      },
    },
    at: 0,
  },
] as AppEvent[];

function livePrompt(seq: number): AppEvent {
  return {
    kind: "received",
    envelope: enveloped(seq, prompts(1))[0],
    at: 0,
  } as AppEvent;
}

test("a live event past the cap moves marks off what it drops, and pages back for it", () => {
  const state = reduceAll(
    INITIAL_STATE,
    ...FULL_W2,
    { kind: "entryMarked", id: 1 },
    livePrompt(MAX_ENTRIES + 2),
  );

  expect(state.conversation.entries[0]?.id).toBe(2);
  expect(findMark(state.browsing, null)).toBe(2);
  expect(state.paging).toEqual({ kind: "more", session: "s2", oldest: 2 });
});

test("a Snapshot pages each conversational role's tab back from its transcript's oldest", () => {
  const state = reduceAll(INITIAL_STATE, ...FULL_W2);

  expect(state.rolePaging).toEqual({ planner: { kind: "more", session: "s2", oldest: 1 } });
});

test("a live event past the cap reopens the paging of a role whose tab's entries it drops", () => {
  const ended = {
    ...reduceAll(INITIAL_STATE, ...FULL_W2),
    rolePaging: { planner: NO_PAGING, architect: NO_PAGING },
  };

  const state = reduce(ended, livePrompt(MAX_ENTRIES + 2));

  expect(state.rolePaging).toEqual({
    planner: { kind: "more", session: "s2", oldest: 2 },
    architect: NO_PAGING,
  });
});

test("a role whose tab the cap empties pages back from the oldest entry the conversation keeps", () => {
  const full = reduceAll(INITIAL_STATE, ...FULL_W2);
  const [first, ...rest] = full.conversation.entries;
  const architect = { ...(first as Entry), tab: "architect" };
  const ended = {
    ...full,
    conversation: { ...full.conversation, entries: [architect, ...rest] },
    rolePaging: { architect: NO_PAGING },
  };

  const state = reduce(ended, livePrompt(MAX_ENTRIES + 2));

  expect(state.rolePaging).toEqual({ architect: { kind: "more", session: "s2", oldest: 2 } });
});

test("a role the Snapshot didn't know pages back from the conversation's oldest event", () => {
  const state = { ...reduceAll(INITIAL_STATE, ...FULL_W2), rolePaging: {} };

  expect(findPaging(state, "architect")).toEqual({ kind: "more", session: "s2", oldest: 1 });
});

test("a role's paging reopened past the cap keeps a refusal, asking from the oldest kept", () => {
  const refused = {
    ...reduceAll(INITIAL_STATE, ...FULL_W2),
    rolePaging: { planner: { kind: "refused", session: "s2", oldest: 1, why: "locked" } as const },
  };

  const state = reduce(refused, livePrompt(MAX_ENTRIES + 2));

  expect(state.rolePaging.planner).toEqual({
    kind: "refused",
    session: "s2",
    oldest: 2,
    why: "locked",
  });
});

test("a live event within the cap leaves the marks and the paging as they were", () => {
  const short = reduceAll(INITIAL_STATE, ...FULL_W2.slice(0, 2), livePrompt(1));

  const state = reduce(short, livePrompt(2));

  expect(state.browsing).toBe(short.browsing);
  expect(state.paging).toBe(short.paging);
});

test("a page past the cap drops the newest entries, moving marks on them to the newest kept", () => {
  const marked = reduceAll(INITIAL_STATE, ...FULL_W2, { kind: "entryMarked", id: MAX_ENTRIES });

  const paged = reduce(
    { ...marked, paging: { kind: "loading", session: "s2", oldest: 1 } },
    receive(
      {
        type: "history_page",
        session: "s2",
        more: true,
        events: [{ seq: 0, session: "s2", payload: { type: "notice", message: "early" } }],
      },
      UNADDRESSED,
    ),
  );

  expect(paged.conversation.entries).toHaveLength(MAX_ENTRIES);
  expect(paged.conversation.entries[0]?.id).toBe(MAX_ENTRIES + 1);
  expect(findMark(paged.browsing, null)).toBe(MAX_ENTRIES - 1);
});

test("an add accepted once the explorer's closed awaits nothing", () => {
  const added = { kind: "path", path: "/srv/app" } as const;
  const state = reduceAll(
    INITIAL_STATE,
    catalog("w1"),
    { kind: "explorerOpened" },
    { kind: "explorerClosed" },
    { kind: "explorerAdded", added },
  );

  expect(state.picker).toMatchObject({ explorer: { kind: "closed" }, adding: { kind: "nothing" } });
  expect(reduce(INITIAL_STATE, { kind: "explorerAdded", added })).toBe(INITIAL_STATE);
});

test("a directory listing with the workspace picker closed changes nothing", () => {
  const state = reduceAll(INITIAL_STATE, ...ON_W2);
  const listing: DirectoryListing = { type: "directory_listing", path: "/", entries: [], total: 0 };
  const envelope = { seq: 99, workspace: null, session: null, payload: listing };

  expect(reduce(state, { kind: "received", envelope, at: 0 })).toBe(state);
});

test.each<
  | ContractChanged
  | HabitatChanged
  | HabitatProgress
  | PairChanged
  | PeerMessageSent
  | ScenarioChanged
>([
  { type: "habitat_changed", workspace_id: "w2", state: "proven", source: "repository" },
  { type: "habitat_progress", workspace_id: "w2", phase: "prove", line: "12 passed" },
  {
    type: "pair_changed",
    pair_id: "p1",
    state: "working",
    provider_task: "t1",
    provider_workspace: "w1",
    consumer_task: "t7",
    consumer_workspace: "w2",
  },
  { type: "contract_changed", pair_id: "p1", version: 2, diff: "-a\n+b\n" },
  {
    type: "peer_message_sent",
    id: "m1",
    pair_id: "p1",
    from_task: "t1",
    from_workspace: "w1",
    to_task: "t7",
    to_workspace: "w2",
    kind: "mail",
    text: "hi",
  },
  {
    type: "scenario_changed",
    scenario_id: 1,
    title: "A late login is refused",
    sentence: "Given an expired token, when a user logs in, then the login is refused.",
    author: "scenario-writer",
    approval: "approved",
    status: "failing",
    needs: ["3"],
  },
])("a workspace's $type changes nothing", (payload) => {
  const state = reduceAll(INITIAL_STATE, ...ON_W2);
  const envelope = { seq: 99, workspace: "w2", session: "s2", payload };

  expect(reduce(state, { kind: "received", envelope, at: 0 })).toBe(state);
});

test("moving the batch view does nothing while the picker is closed, or its batch is gone", () => {
  const gone = { ...INITIAL_STATE, picker: { ...PICKER_OPENED, batch: openBatchView("gone") } };

  expect(reduce(INITIAL_STATE, { kind: "batchMoved", by: 1 })).toEqual(INITIAL_STATE);
  const picking = { ...INITIAL_STATE, picker: PICKER_OPENED };
  expect(reduce(picking, { kind: "batchMoved", by: 1 }).picker).toEqual(PICKER_OPENED);
  expect(reduce(gone, { kind: "batchHighlighted", index: 2 }).picker).toEqual(gone.picker);
});

test("the dialog starting a batch changes nothing while the picker is closed", () => {
  const closed = { ...INITIAL_STATE, picker: { kind: "closed" as const } };

  expect(reduce(closed, { kind: "batchStartOpened" })).toEqual(closed);
});

test("asking to make the session viewed active while on no workspace offers nothing", () => {
  expect(reduceAll(INITIAL_STATE, { kind: "activationAsked" }).activation).toBeNull();
});

test("OwnershipTaken on w2 clears read-only there, leaving w1 as it was", () => {
  const readOnly = (state: AppState) => state.workspaces.map((entry) => entry.readOnly);
  const served = receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: ["w1", "w2"].map((id) => ({ id, label: id, read_only: true, sessions: [] })),
    },
    UNADDRESSED,
  );
  const taken = {
    kind: "received",
    envelope: { seq: 4, workspace: "w2", session: "s2", payload: { type: "ownership_taken" } },
    at: 0,
  } as AppEvent;

  expect(readOnly(reduceAll(INITIAL_STATE, served, ...ON_W2.slice(1), taken))).toEqual([
    true,
    false,
  ]);
});

test("a pick in the nav refused says why under its heading, until a new pick clears it", () => {
  const attaching: AppState = {
    ...INITIAL_STATE,
    place: {
      ...NOWHERE,
      workspace: "w1",
      session: "s1",
      attaching: { type: "attach", workspace: "w1", session: "s2" },
    },
  };

  const refused = reduce(attaching, { kind: "navRefused", why: "busy" });

  expect(refused.navNote).toBe("busy");
  expect(refused.place.attaching).toBeNull();
  expect(refused.sessions.kind).toBe("closed");
  expect(reduce(refused, { kind: "navCleared" }).navNote).toBeNull();
});

test("a pick in the nav refused, then an Attach sent at another session, clears its note", () => {
  const refused = reduceAll(INITIAL_STATE, ...ON_W2, {
    kind: "navRefused",
    why: "No such session",
  });
  const attach = { type: "attach", workspace: "w2", session: "s3" } as const;

  expect(refused.navNote).toBe("No such session");
  expect(reduce(refused, { kind: "attachSent", attach }).navNote).toBeNull();
  expect(reduce(refused, { kind: "batchAttached", attach }).navNote).toBeNull();
  expect(reduce(refused, { kind: "startSent", workspace: "w2" }).navNote).toBeNull();
});

test("a pick in the nav refused, then the app moving to another workspace, clears its note", () => {
  const refused = reduceAll(INITIAL_STATE, ...ON_W2, {
    kind: "navRefused",
    why: "No such session",
  });

  expect(reduce(refused, snapshot("s1", "w1")).navNote).toBeNull();
  expect(reduce(refused, catalog("w1")).navNote).toBeNull();
});

test("a pick in the nav refused keeps its note through events that leave the place be", () => {
  const refused = reduceAll(INITIAL_STATE, ...ON_W2, {
    kind: "navRefused",
    why: "No such session",
  });

  expect(
    reduceAll(INITIAL_STATE, ...ON_W2, { kind: "navRefused", why: "busy" }, catalog("w1", "w2"))
      .navNote,
  ).toBe("busy");
  expect(reduce(refused, snapshot("s2", "w2")).navNote).toBe("No such session");
});

test("toggling a group of tool calls the tab shown doesn't show leaves the state the very same", () => {
  const state = reduceAll(INITIAL_STATE);

  expect(reduce(state, { kind: "groupToggled", id: 9 })).toBe(state);
});

test("moving the mark in an empty conversation marks nothing, and expands no group", () => {
  const state = reduceAll(
    INITIAL_STATE,
    { kind: "markMoved", by: 1 },
    { kind: "conversationEntered" },
  );

  expect(findMark(state.browsing, null)).toBeNull();
  expect(state.browsing.collapses.size).toBe(0);
});

function holdCall(call: number) {
  return {
    type: "tool_call_held" as const,
    call,
    agent_id: "a1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: {},
  };
}

const HOLDING: AppState = {
  ...INITIAL_STATE,
  link: CONNECTED,
  serverVersion: "1.0",
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
  held: [holdCall(1), holdCall(2)],
};

test("the request asked about is placed once, as it arrives, and only it", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });
  const again = reduce(placed, { kind: "heldPlaced", key: "tool_call 1", ratio: 0 });
  const other = reduce(placed, { kind: "heldPlaced", key: "tool_call 2", ratio: 0 });

  expect(placed.heldPlace).toEqual({ key: "tool_call 1", show: "card" });
  expect(again).toBe(placed);
  expect(other).toBe(placed);
  expect(isPageOpen(placed)).toBe(true);
});

test("a request placed under half in view covers the page with its modal", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 0.4 });

  expect(placed.heldPlace).toEqual({ key: "tool_call 1", show: "card and modal" });
  expect(isPageOpen(placed)).toBe(false);
});

test("a request held arriving while a picker hides the conversation is placed with its modal", () => {
  const picking = { ...HOLDING, held: [], picker: PICKER_OPENED };

  const envelope = { seq: 1, session: "s1", workspace: "w1", payload: holdCall(3) };
  const state = reduce(picking, { kind: "received", envelope: envelope as EventEnvelope, at: 0 });

  expect(state.heldPlace).toEqual({ key: "tool_call 3", show: "card and modal" });
});

test("nothing held places nothing", () => {
  const state = reduce(
    { ...HOLDING, held: [] },
    { kind: "heldPlaced", key: "tool_call 1", ratio: 1 },
  );

  expect(state.heldPlace).toBeNull();
});

function receiveHolding(session: string): AppEvent {
  const payload = {
    type: "snapshot",
    session: { id: session, name: session },
    tool_calls: [holdCall(1)],
  };
  return {
    kind: "received",
    envelope: { seq: 3, workspace: "w1", payload },
    at: 0,
  } as AppEvent;
}

test("a request placed in one session leaves another session's same call unplaced", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });

  const elsewhere = reduce(placed, receiveHolding("s2"));

  expect(findHeldShow(elsewhere)).toBeNull();
  expect(elsewhere.heldPlace).toBeNull();
});

test("another session's call out of view opens its modal though one in view was placed before", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });

  const elsewhere = reduce(placed, receiveHolding("s2"));
  const state = reduce(elsewhere, { kind: "heldPlaced", key: "tool_call 1", ratio: 0 });

  expect(findHeldShow(state)).toBe("card and modal");
});

test("another session's call in view shows its card though one out of view was placed before", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 0 });

  const elsewhere = reduce(placed, receiveHolding("s2"));
  const state = reduce(elsewhere, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });

  expect(findHeldShow(state)).toBe("card");
});

test("a fresh snapshot of the same session still holding the request keeps its placement", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });

  const state = reduce(placed, receiveHolding("s1"));

  expect(findHeldShow(state)).toBe("card");
});

function receiveConsulting(session: string): AppEvent {
  const consultation = {
    type: "approval_requested",
    consultation: 1,
    asker: "planner",
    consultant: "reviewer",
    title: "Ship it?",
    asked: 0,
  };
  const payload = {
    type: "snapshot",
    session: { id: session, name: session },
    approvals: [consultation],
    tool_calls: [holdCall(3)],
  };
  return {
    kind: "received",
    envelope: { seq: 3, workspace: "w1", payload },
    at: 0,
  } as AppEvent;
}

test("another session's snapshot asks about its consultation first though its call matches", () => {
  const asking = { ...HOLDING, held: [holdCall(3)] };

  const state = reduce(asking, receiveConsulting("s2"));

  expect(findHeld(state)).toMatchObject({ type: "approval_requested", consultation: 1 });
});

test("a fresh snapshot of the same session keeps asking about the call it asked first", () => {
  const asking = { ...HOLDING, held: [holdCall(3)] };

  const state = reduce(asking, receiveConsulting("s1"));

  expect(findHeld(state)).toMatchObject({ type: "tool_call_held", call: 3 });
});

test("leaving the session viewed for none drops the placement", () => {
  const placed = reduce(HOLDING, { kind: "heldPlaced", key: "tool_call 1", ratio: 1 });

  const state = reduce(placed, catalog());

  expect(state.heldPlace).toBeNull();
});

test("typing in the open shortcut sheet's filter box sets its filter", () => {
  expect(
    reduceAll(
      INITIAL_STATE,
      { kind: "shortcutsOpened" },
      { kind: "shortcutsFiltered", filter: "esc" },
    ).shortcuts,
  ).toEqual({ kind: "open", filter: "esc" });
});

test("closing and reopening the shortcut sheet starts with an empty filter", () => {
  expect(
    reduceAll(
      INITIAL_STATE,
      { kind: "shortcutsOpened" },
      { kind: "shortcutsFiltered", filter: "esc" },
      { kind: "shortcutsClosed" },
      { kind: "shortcutsOpened" },
    ).shortcuts,
  ).toEqual({ kind: "open", filter: "" });
});

test("filtering the closed shortcut sheet leaves it closed", () => {
  expect(reduceAll(INITIAL_STATE, { kind: "shortcutsFiltered", filter: "esc" }).shortcuts).toEqual({
    kind: "closed",
  });
});

const RUNNING_WORK: TaskState = {
  id: "7",
  status: "running",
  task: { prompt: "Work" },
  started_at: "2026-12-09T10:00:00Z",
};

function readFlowOn(filter: FlowFilter, held: AppState["held"]) {
  const state = reduceAll(
    INITIAL_STATE,
    { kind: "flowTabShown", tab: "trace" },
    { kind: "flowFiltered", filter },
  );
  return {
    ...readFlowSource({ ...state, held }),
    tasks: [RUNNING_WORK],
    agents: [{ agentId: "a1", taskId: "7" }],
  };
}

test.each<[string, FlowFilter, AppState["held"], boolean]>([
  ["whose filter drops the running task", "review", [], false],
  [
    "on Needs attention, the running task's agent having a call held",
    "attention",
    [holdCall(1)],
    true,
  ],
  ["on Needs attention with nothing held", "attention", [], false],
])("Flow on the Trace tab %s moves: %s", (_when, filter, held, moves) => {
  expect(isFlowMoving(drawFlow(readFlowOn(filter, held), 0), "session")).toBe(moves);
});

const ARCHITECT_REFUSAL = "Architect can't take attachments; only the planner reads them.";
const UNREAD = "Can't read the files attached: Error: gone";

function readFile(name: string): PromptFile {
  return { name, mediaType: "text/markdown", size: 1, content: "YQ==" };
}

function showTab(key: string | null): AppState {
  const workspaces = [
    { id: "w1", label: "mine", sessions: [{ id: "s1" }], agents: WORKSPACE_ROLES },
  ];
  const envelope = (payload: object, session: string | null): AppEvent =>
    ({
      kind: "received",
      envelope: { seq: 1, workspace: session && "w1", session, payload },
      at: 0,
    }) as AppEvent;
  return reduceAll(
    INITIAL_STATE,
    envelope({ type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null),
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    envelope({ type: "snapshot", session: { id: "s1", name: "today" } }, "s1"),
    { kind: "tabShown", key },
  );
}

function holdFiles(count: number): AppState {
  const state = showTab("planner");
  const files = Array.from({ length: count }, (_, index) => readFile(`held${index}.md`));
  return { ...state, prompt: { ...state.prompt, files } };
}

test.each([
  ["the prompt now talks to the architect", showTab("architect"), ARCHITECT_REFUSAL, 0],
  ["five files are attached already", holdFiles(5), "6 files: at most 5 per message", 5],
])("files read once %s aren't attached, the refusal noted", (_, state, refusal, count) => {
  const attached = reduce(state, {
    kind: "promptFilesAttached",
    files: [readFile("a.md")],
    note: null,
  });

  expect(attached.prompt.files).toHaveLength(count);
  expect(attached.prompt.note).toBe(refusal);
});

test.each([
  ["the prompt now talks to the architect", showTab("architect"), ARCHITECT_REFUSAL],
  ["five files are attached already", holdFiles(5), "6 files: at most 5 per message"],
])("a refusal once %s wins over the note of a file that couldn't be read", (_, state, refusal) => {
  const attached = reduce(state, {
    kind: "promptFilesAttached",
    files: [readFile("a.md")],
    note: UNREAD,
  });

  expect(attached.prompt.note).toBe(refusal);
});

test("files read with none refused are attached, the note of one that couldn't be read kept", () => {
  const attached = reduce(showTab("planner"), {
    kind: "promptFilesAttached",
    files: [readFile("a.md")],
    note: UNREAD,
  });

  expect(attached.prompt.files.map(({ name }) => name)).toEqual(["a.md"]);
  expect(attached.prompt.note).toBe(UNREAD);
});

function buildSnapshot(...payloads: object[]): AppEvent {
  const transcript = enveloped(700, payloads);
  const payload = { type: "snapshot", session: { id: "s2", name: "s2" }, transcript };
  return { kind: "received", envelope: { seq: 900, payload }, at: 0 } as AppEvent;
}

function openWithArchitect(shown: AppEvent): AppState {
  const catalogued = receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w2",
          label: "w2",
          sessions: [{ id: "s2", name: "s2", active: true }],
          agents: [ARCHITECT],
        },
      ],
    },
    UNADDRESSED,
  );
  return reduceAll(INITIAL_STATE, catalogued, { kind: "attachSent", attach: ATTACH }, shown);
}

function buildPlannerPage(more: boolean): AppEvent {
  const events = enveloped(100, prompts(1));
  return receive(
    { type: "history_page", session: "s2", role: "planner", more, events },
    UNADDRESSED,
  );
}

const NOTICE = { type: "notice", message: "coding" };

test("each conversational role whose tab shows nothing is left to fill after a Snapshot", () => {
  expect(listUnfilledRoles(openWithArchitect(buildSnapshot(NOTICE)))).toEqual([
    "planner",
    "architect",
  ]);
});

test("a role whose tab shows an entry isn't left to fill", () => {
  expect(listUnfilledRoles(openWithArchitect(buildSnapshot(...prompts(1))))).toEqual(["architect"]);
});

test("no role is left to fill before a Snapshot, after an empty one, or while its page loads", () => {
  const asked = reduce(openWithArchitect(buildSnapshot(NOTICE)), {
    kind: "earlierAsked",
    role: "planner",
  });

  expect(listUnfilledRoles(INITIAL_STATE)).toEqual([]);
  expect(listUnfilledRoles(openWithArchitect(buildSnapshot()))).toEqual([]);
  expect(listUnfilledRoles(asked)).toEqual(["architect"]);
});

test("a page asked before a Snapshot of the same session is ignored, and the next one shows", () => {
  const asked: AppEvent = { kind: "earlierAsked", role: "planner" };
  const reasked = [asked, buildSnapshot(NOTICE), asked].reduce(
    reduce,
    openWithArchitect(buildSnapshot(NOTICE)),
  );

  const late = reduce(reasked, buildPlannerPage(true));

  expect(late.conversation.entries).toEqual(reasked.conversation.entries);
  expect(late.rolePaging.planner?.kind).toBe("loading");
  const shown = reduce(late, buildPlannerPage(false));
  expect(shown.rolePaging.planner).toEqual(NO_PAGING);
  expect(shown.conversation.entries.length).toBeGreaterThan(late.conversation.entries.length);
});

test("a refusal of a page asked before a Snapshot refuses nothing, and the next page shows", () => {
  const before = openWithArchitect(buildSnapshot(NOTICE));
  const { generation } = before.conversation;
  const reasked = [
    { kind: "earlierAsked", role: "planner" },
    buildSnapshot(NOTICE),
    { kind: "earlierAsked", role: "planner" },
    { kind: "earlierRefused", role: "planner", why: "locked", generation },
  ] as AppEvent[];
  const refused = reasked.reduce(reduce, before);

  expect(refused.rolePaging.planner?.kind).toBe("loading");
  expect(reduce(refused, buildPlannerPage(false)).rolePaging.planner).toEqual(NO_PAGING);
});

test("a Snapshot of another session awaits no page that loaded for the session before", () => {
  const loading = reduce(openWithArchitect(buildSnapshot(NOTICE)), {
    kind: "earlierAsked",
    role: null,
  });
  expect(reduce(loading, snapshot("s1")).latePages).toEqual({});
  expect(reduce(loading, buildSnapshot(NOTICE)).latePages).toEqual({ "": 1 });
});

test("a role's page asked before the link dropped isn't awaited, and the page asked anew shows", () => {
  const asked: AppEvent = { kind: "earlierAsked", role: "planner" };
  const dropped: AppEvent = { kind: "linkChanged", state: RECONNECTING };
  const connected: AppEvent = { kind: "linkChanged", state: CONNECTED };
  const reattached = [asked, dropped, connected, buildSnapshot(NOTICE)].reduce(
    reduce,
    openWithArchitect(buildSnapshot(NOTICE)),
  );

  const shown = [asked, buildPlannerPage(false)].reduce(reduce, reattached);

  expect(reattached.latePages.planner ?? 0).toBe(0);
  expect(shown.rolePaging.planner).toEqual(NO_PAGING);
  expect(shown.conversation.entries.length).toBeGreaterThan(reattached.conversation.entries.length);
});

test("the unfiltered page asked before the link dropped isn't awaited, and the one asked anew shows", () => {
  const asked: AppEvent = { kind: "earlierAsked", role: null };
  const page = receive(
    {
      type: "history_page",
      session: "s2",
      more: false,
      events: enveloped(100, prompts(1)),
    },
    UNADDRESSED,
  );
  const dropped: AppEvent = { kind: "linkChanged", state: RECONNECTING };
  const reattached = [asked, dropped, buildSnapshot(NOTICE)].reduce(
    reduce,
    openWithArchitect(buildSnapshot(NOTICE)),
  );

  const shown = [asked, page].reduce(reduce, reattached);

  expect(reattached.latePages[""] ?? 0).toBe(0);
  expect(shown.paging).toEqual(NO_PAGING);
  expect(shown.conversation.entries.length).toBeGreaterThan(reattached.conversation.entries.length);
});

test("pages loading or late when the link drops are awaited no more, so they may be asked again", () => {
  const asked: AppEvent = { kind: "earlierAsked", role: "planner" };
  const loading = [asked, buildSnapshot(NOTICE), asked].reduce(
    reduce,
    openWithArchitect(buildSnapshot(NOTICE)),
  );

  const dropped = reduce(loading, { kind: "linkChanged", state: RECONNECTING });

  expect(dropped.rolePaging.planner?.kind).toBe("more");
  expect(dropped.latePages).toEqual({});
});

test("a refusal from before a Snapshot that left no page late changes no paging", () => {
  const shown = openWithArchitect(buildSnapshot(NOTICE));
  const refused: AppEvent = {
    kind: "earlierRefused",
    role: "planner",
    why: "locked",
    generation: 0,
  };

  const state = reduce(shown, refused);

  expect(state.rolePaging).toEqual(shown.rolePaging);
  expect(state.latePages).toEqual({ planner: 0 });
});

const BATCH: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: [],
  spec: { name: "bug-sweep" },
};

test.each<[string, Confirm, object, boolean]>([
  [
    "deleting a batch deleted",
    confirmDeleteBatch("bug-sweep"),
    { type: "batch_deleted", name: "bug-sweep" },
    false,
  ],
  [
    "deleting a batch changed",
    confirmDeleteBatch("bug-sweep"),
    { type: "batch_changed", batch: BATCH },
    true,
  ],
  [
    "stopping a batch deleted",
    confirmStopNow(BATCH),
    { type: "batch_deleted", name: "bug-sweep" },
    false,
  ],
  [
    "stopping a batch changed",
    confirmStopNow(BATCH),
    { type: "batch_changed", batch: BATCH },
    true,
  ],
  ["a reset", confirmReset("planner"), { type: "batch_deleted", name: "bug-sweep" }, true],
])("a confirmation of %s stays only while its batch does", (_case, confirm, payload, stays) => {
  const asking = reduceAll(
    INITIAL_STATE,
    receive({ type: "batch_changed", batch: BATCH }, UNADDRESSED),
    {
      kind: "confirmOpened",
      confirm,
    },
  );

  expect(reduce(asking, receive(payload, UNADDRESSED)).confirm).toEqual(stays ? confirm : null);
});

function makeRunning(count: number): BatchSummary {
  const repos = Array.from({ length: count }, (_, index) => ({
    repo: `/src/r${index}`,
    state: "running" as const,
    reason: "",
    stage: 0,
    phase: 0,
    workspace_id: null,
  }));
  return { ...BATCH, repos };
}

test.each<[string, object]>([
  [
    "a catalog",
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [],
      batches: [makeRunning(1)],
    },
  ],
  ["a batch change", { type: "batch_changed", batch: makeRunning(1) }],
])("a stop-now confirmation counts the running work afresh on %s", (_case, payload) => {
  const asking = reduceAll(
    INITIAL_STATE,
    receive({ type: "batch_changed", batch: makeRunning(3) }, UNADDRESSED),
    {
      kind: "confirmOpened",
      confirm: confirmStopNow(makeRunning(3)),
    },
  );

  const confirm = reduce(asking, receive(payload, UNADDRESSED)).confirm;

  expect(confirm?.message).toBe("Cancel the running work in 1 repository?");
  expect(confirm?.command).toEqual({ type: "stop_batch", name: "bug-sweep", mode: "now" });
});
