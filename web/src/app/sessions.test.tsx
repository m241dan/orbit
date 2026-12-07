/** Renaming and deleting sessions in the session picker, through the app over a fake control plane. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { event, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

const WELCOME = event(1, { type: "welcome", command_id: "h1", server_version: "1.2" });
const MAIN = { id: "s1", name: "main", active: true, state: "idle" };
const OLD = { id: "s2", name: "old" };

/** Makes the command ids `c1`, `c2` and on. */
function counter(): () => string {
  let count = 0;
  return () => {
    count += 1;
    return `c${count}`;
  };
}

/** The catalog at `seq` serving w1 with `sessions`. */
function catalog(seq: number, sessions: object[] = [MAIN, OLD]) {
  return event(seq, {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [{ id: "w1", label: "mine", sessions }],
  });
}

/** The app welcomed, served `served`, with w1's session picker open on row `row`. */
function picking(row = 1, served: object = catalog(2)) {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={counter()} />);
  act(() => fakes.sockets.last.open());
  act(() => fakes.sockets.last.receive(WELCOME));
  act(() => fakes.sockets.last.receive(served));
  press({ key: "Enter" });
  for (const _ of Array(row)) {
    press({ key: "j", code: "KeyJ" });
  }
  return fakes.sockets;
}

type Sockets = ReturnType<typeof picking>;

/** Press the key `init` describes on `target`, by default the page. */
function press(init: object, target: Element = document.body): void {
  fireEvent.keyDown(target, init);
}

/** The payloads of the commands of `type` sent on the socket opened last. */
function listSent(sockets: Sockets, type: string) {
  return sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .map((command) => command.payload);
}

/** The id of the command of `type` sent last on the socket opened last. */
function lastId(sockets: Sockets, type: string): string | undefined {
  return sockets.last
    .commands()
    .filter((command) => command.payload.type === type)
    .at(-1)?.command_id;
}

/** The name box of the session picker. */
function nameBox(): HTMLInputElement {
  return screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement;
}

/** The session picker's rows, each its buttons. */
function listRowButtons(): HTMLButtonElement[][] {
  const dialog = screen.getByRole("dialog", { name: "Sessions" });
  return within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button") as HTMLButtonElement[]);
}

/** The names the session picker's rows open with, before what's known of each. */
function sessionNames(): string[] {
  return listRowButtons().map((buttons) => buttons[0]?.textContent?.split(" · ")[0] ?? "");
}

/** The text of the session picker's note under its list. */
function note(): string | null {
  return screen.queryByRole("alert")?.textContent ?? null;
}

test("r on old, typing older and enter renames it, and the catalog after lists it so", () => {
  const sockets = picking();

  press({ key: "r", code: "KeyR" });
  const box = nameBox();
  expect(box.value).toBe("old");
  expect(screen.getByText("enter rename · esc back")).toBeTruthy();
  fireEvent.change(box, { target: { value: "older" } });
  press({ key: "Enter" }, box);
  act(() => sockets.last.receive(catalog(3, [MAIN, { ...OLD, name: "older" }])));

  expect(listSent(sockets, "rename_session")).toEqual([
    { type: "rename_session", session_id: "s2", name: "older" },
  ]);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(sessionNames()).toEqual(["Resume main", "older", "New session"]);
});

test("an emptied name box keeps the old name, sending nothing, and esc goes back", () => {
  const sockets = picking();

  press({ key: "r", code: "KeyR" });
  fireEvent.change(nameBox(), { target: { value: " " } });
  press({ key: "Enter" }, nameBox());
  press({ key: "r", code: "KeyR" });
  press({ key: "Escape" }, nameBox());

  expect(listSent(sockets, "rename_session")).toEqual([]);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("x on old asks first, and y deletes it, the catalog after leaving it out", () => {
  const sockets = picking();

  press({ key: "x", code: "KeyX" });
  const confirm = screen.getByRole("alertdialog", { name: "Delete session" });
  expect(confirm.textContent).toContain(
    'Delete "old"? Its tasks and review state are gone for good.',
  );
  press({ key: "y", code: "KeyY" });
  act(() => sockets.last.receive(catalog(3, [MAIN])));

  expect(listSent(sockets, "delete_session")).toEqual([
    { type: "delete_session", session_id: "s2" },
  ]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(sessionNames()).toEqual(["Resume main", "New session"]);
});

test.each([
  ["n", { key: "n", code: "KeyN" }],
  ["esc", { key: "Escape" }],
])("%s in the delete's confirmation deletes nothing", (_key, init) => {
  const sockets = picking();

  press({ key: "x", code: "KeyX" });
  press(init);

  expect(listSent(sockets, "delete_session")).toEqual([]);
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("the delete's buttons answer it with the mouse", () => {
  const sockets = picking();

  press({ key: "x", code: "KeyX" });
  fireEvent.click(screen.getByRole("button", { name: "cancel" }));
  press({ key: "x", code: "KeyX" });
  fireEvent.click(screen.getByRole("button", { name: "delete" }));

  expect(listSent(sockets, "delete_session")).toHaveLength(1);
});

test("x on the open session is refused here, saying why under the list", () => {
  const sockets = picking(0);

  press({ key: "x", code: "KeyX" });

  expect(note()).toBe("Can't delete the open session.");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(listSent(sockets, "delete_session")).toEqual([]);
});

test("a refused rename shows why under the list, until the next rename", () => {
  const sockets = picking();
  press({ key: "r", code: "KeyR" });
  fireEvent.change(nameBox(), { target: { value: "older" } });
  press({ key: "Enter" }, nameBox());
  const why = "Couldn't save the session.";

  act(() =>
    sockets.last.receive(
      event(3, {
        type: "command_refused",
        command_id: lastId(sockets, "rename_session"),
        code: "internal",
        message: why,
      }),
    ),
  );

  expect(note()).toBe(why);
  press({ key: "r", code: "KeyR" });
  expect(note()).toBeNull();
});

test("each saved session's row has rename and delete buttons, disabled where refused", () => {
  picking(0, catalog(2, [MAIN, OLD, { id: "s3", name: "theirs", locked: true }]));

  expect(
    listRowButtons().map((buttons) => buttons.slice(1).map((button) => button.disabled)),
  ).toEqual([[false, true], [false, false], [true, true], []]);
});

test("a row's rename button highlights it and renames its session", () => {
  picking(0);

  fireEvent.click(listRowButtons()[1]?.[1] as HTMLButtonElement);

  expect(nameBox().value).toBe("old");
  expect(screen.getByRole("button", { current: true }).textContent).toBe("old");
});

/** Click the button of the session picker's name box. */
function clickNameBoxButton(): void {
  const box = nameBox().parentElement as HTMLElement;
  fireEvent.click(within(box).getByRole("button"));
}

/** Change the name box to `older` and click its button, checking it renames and sends nothing else. */
function checkButtonRenames(sockets: Sockets): void {
  expect(within(nameBox().parentElement as HTMLElement).getByRole("button").textContent).toBe(
    "Save",
  );
  const before = sockets.last.commands().length;
  fireEvent.change(nameBox(), { target: { value: "older" } });
  clickNameBoxButton();

  expect(
    sockets.last
      .commands()
      .slice(before)
      .map((command) => command.payload),
  ).toEqual([{ type: "rename_session", session_id: "s2", name: "older" }]);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
}

test("a row's rename button, then the name box's button, renames the session", () => {
  const sockets = picking(0);

  fireEvent.click(listRowButtons()[1]?.[1] as HTMLButtonElement);

  checkButtonRenames(sockets);
});

test("r, then the name box's button, renames the session", () => {
  const sockets = picking();

  press({ key: "r", code: "KeyR" });

  checkButtonRenames(sockets);
});

test("the name box's button, naming a new session, starts it", () => {
  const sockets = picking(2);

  press({ key: "Enter" });
  expect(within(nameBox().parentElement as HTMLElement).getByRole("button").textContent).toBe(
    "Start",
  );
  fireEvent.change(nameBox(), { target: { value: "fresh" } });
  clickNameBoxButton();

  expect(listSent(sockets, "new_session")).toEqual([{ type: "new_session", name: "fresh" }]);
});

test("a row's delete button highlights it and asks before deleting its session", () => {
  picking(0);

  fireEvent.click(listRowButtons()[1]?.[2] as HTMLButtonElement);

  expect(screen.getByRole("alertdialog", { name: "Delete session" })).toBeTruthy();
});

test("the conversation's title follows a rename of the open session", () => {
  const sockets = picking(0);
  press({ key: "Enter" });
  act(() =>
    sockets.last.receive(event(3, { type: "snapshot", session: { id: "s1", name: "main" } }, "w1")),
  );
  press({ key: "p", code: "KeyP", ctrlKey: true });
  press({ key: "r", code: "KeyR" });
  fireEvent.change(nameBox(), { target: { value: "today" } });
  press({ key: "Enter" }, nameBox());

  act(() => sockets.last.receive(catalog(4, [{ ...MAIN, name: "today" }, OLD])));

  expect(listSent(sockets, "rename_session")).toEqual([
    { type: "rename_session", session_id: "s1", name: "today" },
  ]);
  expect(screen.getByRole("heading", { level: 2, name: /^Conversation/ }).textContent).toBe(
    "Conversation — today",
  );
});
