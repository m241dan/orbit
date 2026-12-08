/** Firing triggers in the app: their keys, the footer and the top bar's Triggers menu. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { TriggerEntry } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of s1 on w1, or of none for a `null` session. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

const BROWSER_TESTS: TriggerEntry = {
  name: "browser-tests",
  label: "Browser tests",
  manual: true,
  roles: ["checker"],
  tab: null,
};

/** The app over fake sockets, viewing s1 on w1, the Catalog listing `triggers`. */
function viewing(triggers: readonly TriggerEntry[] = SHIPPED_TRIGGERS): Socket {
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
      triggers,
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
  return socket;
}

/** Press `letter` held with `ctrl`, or with `alt` if `held` says so, on `target`. */
function hold(letter: string, held: "ctrl" | "alt" = "ctrl", target: Element = document.body) {
  const init = held === "ctrl" ? { ctrlKey: true } : { altKey: true };
  act(() => {
    fireEvent.keyDown(target, { key: letter, code: `Key${letter.toUpperCase()}`, ...init });
  });
}

/** Press the plain key `key` on what has focus. */
function press(key: string): void {
  act(() => {
    fireEvent.keyDown(document.activeElement ?? document.body, { key });
  });
}

/** The commands sent on `socket` but those getting onto the session: Hello, Watch and Attach. */
function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((command) => !["hello", "watch", "attach"].includes(command.type));
}

/** The top bar's Triggers button. */
function triggersButton(): HTMLButtonElement {
  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  return within(toolbar).getByRole("button", { name: "Triggers" }) as HTMLButtonElement;
}

/** The titles of the Triggers menu's items, opening it: each label, with its key where it has one. */
function menuItems(): string[] {
  fireEvent.click(triggersButton());
  return within(screen.getByRole("menu", { name: "Triggers" }))
    .getAllByRole("menuitem")
    .map((item) => item.title);
}

/** What the footer lists. */
function footer(): string[] {
  return within(screen.getByRole("list", { name: "Keys" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

test("with the shipped triggers, ctrl+g, ctrl+d, ctrl+u and ctrl+a each fire their own", () => {
  const socket = viewing();

  for (const letter of ["g", "d", "u", "a"]) {
    hold(letter);
  }

  expect(sent(socket)).toEqual(
    ["super-review", "knowledge-review", "knowledge-sweep", "overview"].map((trigger) => ({
      type: "fire_trigger",
      trigger,
    })),
  );
});

test("the footer lists the trigger keys by their triggers' labels", () => {
  viewing();

  expect(footer()).toEqual(
    expect.arrayContaining([
      "ctrl+g Super review",
      "ctrl+d Knowledge review",
      "ctrl+u Knowledge sweep",
      "ctrl+a Update overview",
    ]),
  );
});

test("with knowledge-review left out of the Catalog, ctrl+d does nothing and nothing shows it", () => {
  const socket = viewing(SHIPPED_TRIGGERS.filter((entry) => entry.name !== "knowledge-review"));

  hold("d");

  expect(sent(socket)).toEqual([]);
  expect(footer().filter((shown) => shown.startsWith("ctrl+d"))).toEqual([]);
  expect(menuItems()).toEqual([
    "Super review (ctrl+g)",
    "Knowledge sweep (ctrl+u)",
    "Update overview (ctrl+a)",
  ]);
});

test("a menu item shows its trigger's key as a badge, a project's trigger none", () => {
  viewing([...SHIPPED_TRIGGERS, BROWSER_TESTS]);
  fireEvent.click(triggersButton());
  const menu = screen.getByRole("menu", { name: "Triggers" });

  expect(
    within(menu).getByRole("menuitem", { name: "Super review" }).querySelector("kbd")?.textContent,
  ).toBe("ctrl+g");
  expect(
    within(menu).getByRole("menuitem", { name: "Browser tests" }).querySelector("kbd"),
  ).toBeNull();
});

test("a project trigger labelled Browser tests shows in the menu and fires", () => {
  const socket = viewing([...SHIPPED_TRIGGERS, BROWSER_TESTS]);

  expect(menuItems()).toContain("Browser tests");
  fireEvent.click(screen.getByRole("menuitem", { name: "Browser tests" }));

  expect(sent(socket)).toEqual([{ type: "fire_trigger", trigger: "browser-tests" }]);
  expect(screen.queryByRole("menu", { name: "Triggers" })).toBeNull();
});

test("the Triggers button closes its menu again", () => {
  viewing();

  fireEvent.click(triggersButton());
  fireEvent.click(triggersButton());

  expect(screen.queryByRole("menu", { name: "Triggers" })).toBeNull();
  expect(triggersButton().getAttribute("aria-expanded")).toBe("false");
});

test("the Triggers menu closes under a confirm, its button disabled, and stays closed after", () => {
  viewing();
  fireEvent.click(triggersButton());

  hold("n", "alt");

  const covered = screen.queryByRole("menu", { name: "Triggers" });
  const disabled = triggersButton().disabled;
  press("n");

  expect(covered).toBeNull();
  expect(disabled).toBe(true);
  expect(screen.queryByRole("menu", { name: "Triggers" })).toBeNull();
});

test("the top bar leaves the Triggers button out while the Catalog lists no manual trigger", () => {
  viewing(SHIPPED_TRIGGERS.filter((entry) => !entry.manual));

  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  expect(within(toolbar).queryByRole("button", { name: "Triggers" })).toBeNull();
});

test("while typing in the prompt, ctrl+a, ctrl+d and ctrl+u fire nothing but ctrl+g does", () => {
  const socket = viewing();
  press("i");
  const box = screen.getByRole("textbox", { name: /^Prompt/ });

  for (const letter of ["a", "d", "u", "g"]) {
    hold(letter, "ctrl", box);
  }

  expect(sent(socket)).toEqual([{ type: "fire_trigger", trigger: "super-review" }]);
});

test("a refused FireTrigger shows its reason in the conversation", () => {
  const socket = viewing();

  hold("a");
  const fired = socket().commands().at(-1);
  receive(
    socket,
    {
      type: "command_refused",
      command_id: fired?.command_id,
      code: "not_configured",
      message: "The overview-writer role is disabled in this project's config.",
    },
    null,
  );

  expect(fired?.payload).toEqual({ type: "fire_trigger", trigger: "overview" });
  expect(screen.getByRole("region", { name: /^Conversation/ }).textContent).toContain(
    "The overview-writer role is disabled in this project's config.",
  );
});
