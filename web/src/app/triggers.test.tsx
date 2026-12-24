import { act, fireEvent, screen, within } from "@testing-library/react";
import type { TriggerEntry } from "../protocol";
import { pickFirstSession, receive, type Socket, serveApp, TODAY } from "../testing/app";
import { SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";

const BROWSER_TESTS: TriggerEntry = {
  name: "browser-tests",
  label: "Browser tests",
  manual: true,
  roles: ["checker"],
  tab: null,
};

function viewing(triggers: readonly TriggerEntry[] = SHIPPED_TRIGGERS): Socket {
  const workspace = { id: "w1", label: "mine", sessions: [TODAY], agents: WORKSPACE_ROLES };
  const { socket } = serveApp({ triggers, workspaces: [workspace] });
  pickFirstSession();
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
  return socket;
}

function hold(letter: string, held: "ctrl" | "alt" = "ctrl", target: Element = document.body) {
  const init = held === "ctrl" ? { ctrlKey: true } : { altKey: true };
  act(() => {
    fireEvent.keyDown(target, { key: letter, code: `Key${letter.toUpperCase()}`, ...init });
  });
}

function press(key: string): void {
  act(() => {
    fireEvent.keyDown(document.activeElement ?? document.body, { key });
  });
}

function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((command) => !["hello", "watch", "attach"].includes(command.type));
}

function triggersButton(): HTMLButtonElement {
  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  return within(toolbar).getByRole("button", { name: "Triggers" }) as HTMLButtonElement;
}

function menuItems(): string[] {
  fireEvent.click(triggersButton());
  return within(screen.getByRole("menu", { name: "Triggers" }))
    .getAllByRole("menuitem")
    .map((item) => item.title);
}

test("with knowledge-review left out of the Catalog, ctrl+d does nothing and nothing shows it", () => {
  const socket = viewing(SHIPPED_TRIGGERS.filter((entry) => entry.name !== "knowledge-review"));

  hold("d");

  expect(sent(socket)).toEqual([]);
  expect(menuItems()).toEqual([
    "Super review (ctrl+g)",
    "Knowledge sweep (ctrl+u)",
    "Update overview (ctrl+a)",
  ]);
});

test("the Triggers button shows its label beside its icons, its name and title Triggers", () => {
  viewing();

  expect(triggersButton().textContent).toBe("Triggers");
  expect(triggersButton().title).toBe("Triggers");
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
  const menu = screen.getByRole("menu", { name: "Triggers" });
  expect(menu.id).not.toBe("");
  expect(triggersButton().getAttribute("aria-controls")).toBe(menu.id);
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
