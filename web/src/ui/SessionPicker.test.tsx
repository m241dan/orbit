/** The session picker's rows, their buttons, note, hint and name box. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { SessionsBox } from "../state/app";
import { NO_WORK } from "../view/sessions";
import { SessionPicker, type SessionRow } from "./SessionPicker";

const ROWS: SessionRow[] = [
  {
    key: "s1",
    label: "Resume main · active",
    active: true,
    work: NO_WORK,
    openable: true,
    changes: { renamable: true, deletable: false },
  },
  {
    key: "s2",
    label: "theirs · open in another orbit",
    active: false,
    work: NO_WORK,
    openable: false,
    changes: { renamable: false, deletable: false },
  },
  { key: "", label: "New session", active: false, work: NO_WORK, openable: true, changes: null },
];

/** The picker's callbacks, each a mock. */
function makeActions() {
  return {
    onPick: vi.fn(),
    onHighlight: vi.fn(),
    onRename: vi.fn(),
    onRemove: vi.fn(),
    onName: vi.fn(),
    onSubmit: vi.fn(),
  };
}

const LIST: SessionsBox = { kind: "list" };

/** The name box naming a new session, `text` typed. */
function makeNaming(text: string): SessionsBox {
  return { kind: "naming", text };
}

/** The name box renaming the session s1, `text` typed. */
function makeRenaming(text: string): SessionsBox {
  return { kind: "renaming", session: "s1", text };
}

function shown(
  box: SessionsBox = LIST,
  note: string | null = null,
  submitLabel = "Start",
  rows: readonly SessionRow[] = ROWS,
) {
  const actions = makeActions();
  render(
    <SessionPicker
      rows={rows}
      highlighted={0}
      note={note}
      hint="j/k move"
      box={box}
      submitLabel={submitLabel}
      actions={actions}
    />,
  );
  return actions;
}

/** The buttons of the row `index` of the picker shown. */
function listRowButtons(index: number): HTMLButtonElement[] {
  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  const item = within(dialog).getAllByRole("listitem")[index];
  if (item === undefined) {
    throw new Error(`No row ${index}.`);
  }
  return within(item).getAllByRole("button") as HTMLButtonElement[];
}

test("each row is listed, the highlighted one marked and others dim", () => {
  shown();
  const rows = [0, 1, 2].map((index) => listRowButtons(index)[0]);

  expect(rows.map((row) => row?.textContent)).toEqual([
    "Resume main · active",
    "theirs · open in another orbit",
    "New session",
  ]);
  expect(rows[0]?.getAttribute("aria-current")).toBe("true");
  expect(rows[0]?.className).toBe("row nav-item highlighted");
  expect(rows[1]?.className).toBe("row nav-item dim");
  expect(rows[1]?.getAttribute("aria-disabled")).toBe("true");
  expect(rows[2]?.getAttribute("aria-disabled")).toBeNull();
  expect(screen.getByText("j/k move")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a saved session's row has rename and delete buttons, disabled where they'd be refused", () => {
  shown();

  expect(listRowButtons(0).map((button) => [button.textContent, button.disabled])).toEqual([
    ["Resume main · active", false],
    ["Rename", false],
    ["Delete", true],
  ]);
  expect(
    listRowButtons(1)
      .slice(1)
      .map((button) => button.disabled),
  ).toEqual([true, true]);
  expect(listRowButtons(2)).toHaveLength(1);
});

test("a row's rename and delete buttons call back with its index", () => {
  const actions = makeActions();
  const rows = ROWS.map((row) => ({
    ...row,
    changes: row.changes && { renamable: true, deletable: true },
  }));
  render(
    <SessionPicker
      rows={rows}
      highlighted={0}
      note={null}
      hint=""
      box={LIST}
      submitLabel="Start"
      actions={actions}
    />,
  );

  fireEvent.click(listRowButtons(1)[1] as HTMLButtonElement);
  fireEvent.click(listRowButtons(1)[2] as HTMLButtonElement);

  expect(actions.onRename).toHaveBeenCalledWith(1);
  expect(actions.onRemove).toHaveBeenCalledWith(1);
  expect(actions.onPick).not.toHaveBeenCalled();
});

test("a click picks its row", () => {
  const { onPick } = shown();

  fireEvent.click(screen.getByRole("button", { name: "New session" }));

  expect(onPick).toHaveBeenCalledWith(2);
});

test("focus moving to a row highlights it", () => {
  const { onHighlight, onPick } = shown();

  fireEvent.focus(screen.getByRole("button", { name: "theirs · open in another orbit" }));

  expect(onHighlight).toHaveBeenCalledWith(1);
  expect(onPick).not.toHaveBeenCalled();
});

test.each<[string, SessionsBox]>([
  ["the list", LIST],
  ["the delete confirmation", { kind: "deleting", session: "s1", name: "main" }],
])("over %s the note shows under the list, with no name box", (_case, box) => {
  shown(box, "Can't switch");

  expect(screen.getByRole("alert").textContent).toBe("Can't switch");
  expect(screen.getByRole("alert").className).toBe("note switcher-note");
  expect(screen.getByText("j/k move")).not.toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

test.each<[string, string, SessionsBox]>([
  ["naming a new session", "new", makeNaming("new")],
  ["renaming a session", "old", makeRenaming("old")],
])(
  "while %s, the name box shows its text, and the note in place of the hint",
  (_case, text, box) => {
    shown(box, "Can't rename");

    const input = screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement;
    expect(input.value).toBe(text);
    expect(screen.getByRole("alert").textContent).toBe("Can't rename");
    expect(screen.getByRole("alert").className).toBe("hint note switcher-hint");
    expect(screen.queryByText("j/k move")).toBeNull();
  },
);

test("the name box shows the name typed, focused, and takes typing and the mouse", () => {
  const { onName, onSubmit } = shown(makeNaming("au"));
  const box = screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement;

  expect(box.value).toBe("au");
  expect(box.placeholder).toBe("Name (empty: the date and time)");
  expect(document.activeElement).toBe(box);
  fireEvent.change(box, { target: { value: "auth" } });
  fireEvent.click(screen.getByRole("button", { name: "Start" }));

  expect(onName).toHaveBeenCalledWith("auth");
  expect(onSubmit).toHaveBeenCalledWith("au");
});

test("the name box's button says what it's given, Save while renaming", () => {
  const { onSubmit } = shown(makeRenaming("old"), null, "Save");
  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  const box = within(dialog).getByRole("textbox").parentElement as HTMLElement;

  fireEvent.click(within(box).getByRole("button"));

  expect(within(box).getByRole("button").textContent).toBe("Save");
  expect(within(dialog).queryByRole("button", { name: "Start" })).toBeNull();
  expect(onSubmit).toHaveBeenCalledWith("old");
});

test("the name box keeps focus when the highlight moves", () => {
  const props = {
    rows: ROWS,
    note: null,
    hint: "",
    box: makeNaming("au"),
    submitLabel: "Start",
    actions: makeActions(),
  };
  const { rerender } = render(<SessionPicker highlighted={2} {...props} />);
  const box = screen.getByRole("textbox", { name: "Session name" });

  rerender(<SessionPicker highlighted={0} {...props} />);

  expect(document.activeElement).toBe(box);
});

test("a row's task counts each show beside their status icon, named by its word, then the cost", () => {
  const counted: SessionRow = {
    key: "s1",
    label: "main · running",
    active: false,
    work: {
      counts: [
        { status: "completed", count: 3 },
        { status: "running", count: 1 },
        { status: "pending", count: 2 },
      ],
      cost: "1.2M tok · $0.84",
    },
    openable: true,
    changes: null,
  };
  shown(LIST, null, "Start", [counted]);
  const row = listRowButtons(0)[0];
  if (row === undefined) {
    throw new Error("No row.");
  }

  expect(
    within(row)
      .getAllByRole("img")
      .map((icon) => [icon.parentElement?.textContent, icon.getAttribute("aria-label")]),
  ).toEqual([
    ["3", "done"],
    ["1", "running"],
    ["2", "pending"],
  ]);
  expect(row.textContent).toBe("main · running · 312 · 1.2M tok · $0.84");
  expect(row.textContent).not.toMatch(/[✅⏳◜📝❌]/u);
});

test("a row costing without tasks shows the cost alone", () => {
  const spent: SessionRow = {
    key: "s1",
    label: "main",
    active: false,
    work: { counts: [], cost: "$0.84" },
    openable: true,
    changes: null,
  };
  shown(LIST, null, "Start", [spent]);
  const row = listRowButtons(0)[0];
  if (row === undefined) {
    throw new Error("No row.");
  }

  expect(row.textContent).toBe("main · $0.84");
  expect(within(row).queryAllByRole("img")).toEqual([]);
});

test("the active session's note shows as a pill, its row's words the same", () => {
  shown();
  const row = listRowButtons(0)[0];
  if (row === undefined) {
    throw new Error("No row.");
  }

  expect(row.querySelector(".pill.running")?.textContent).toBe("active");
  expect(row.textContent).toBe("Resume main · active");
  expect(listRowButtons(1)[0]?.querySelector(".pill")).toBeNull();
});

test("the picker is a quick switcher near the top of the page", () => {
  shown();

  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  expect(dialog.className).toBe("dialog switcher");
  expect(dialog.parentElement?.className).toBe("overlay switching");
});
