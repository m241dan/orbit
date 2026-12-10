/** The nav collapsed to its rail of icons in the app: alt+b, its toggle, and what its icons do. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { NAV_RAIL_KEY } from "../state/navRail";
import { event, FakeMedia, FakePreferences, fakeDeps } from "../testing/fakes";
import { NARROWEST_QUERY } from "../view/nav";
import { App } from "./App";
import { startLink } from "./connect";

const WELCOME = event(1, { type: "welcome", command_id: "h1", server_version: "1.2" });
const CATALOG = event(2, {
  type: "catalog",
  agents: [],
  lanes: [],
  triggers: [],
  batches: [],
  workspaces: [
    {
      id: "w1",
      label: "auth-service",
      path: "/src/auth",
      sessions: [{ id: "s1", name: "auth rework", active: true, state: "idle" }],
    },
  ],
});

/** The app welcomed and served `CATALOG`, keeping `preferences`, the window as `media` says. */
function serve(preferences = new FakePreferences(), media = new FakeMedia()) {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  const rendered = render(
    <App
      startLink={start}
      clock={fakes.clock}
      newId={() => "c1"}
      preferences={preferences}
      media={media}
    />,
  );
  act(() => fakes.sockets.last.open());
  act(() => fakes.sockets.last.receive(WELCOME));
  act(() => fakes.sockets.last.receive(CATALOG));
  return { sockets: fakes.sockets, preferences, container: rendered.container };
}

/** The app as `serve` serves it, viewing `auth rework` of w1, picked by keys. */
function viewing(preferences = new FakePreferences(), media = new FakeMedia()) {
  const served = serve(preferences, media);
  press({ key: "Enter" });
  press({ key: "Enter" });
  act(() =>
    served.sockets.last.receive(
      event(3, { type: "snapshot", session: { id: "s1", name: "auth rework" } }, "w1"),
    ),
  );
  return served;
}

/** Press the key `init` describes on the page. */
function press(init: object): void {
  fireEvent.keyDown(document.body, init);
}

/** Press `alt+b`, as a Mac names it too, where it types `∫`. */
function pressAltB(): void {
  press({ key: "∫", code: "KeyB", altKey: true });
}

/** The nav. */
function findNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Workspaces and sessions" });
}

/** The nav's button named `name`. */
function findButton(name: string): HTMLButtonElement {
  return within(findNav()).getByRole("button", { name }) as HTMLButtonElement;
}

/** The mode the page's columns show the nav in. */
function findNavMode(container: HTMLElement): string | undefined {
  return container.querySelector<HTMLElement>(".app")?.dataset.navMode;
}

/** The rail's icons between the badge and its foot. */
function findRailItems(): HTMLElement {
  const items = findNav().querySelector<HTMLElement>(".rail-items");
  expect(items).not.toBeNull();
  return items as HTMLElement;
}

test("alt+b collapses the nav to its rail, keeping the choice, and alt+b again shows it in full", () => {
  const { preferences, container } = viewing();

  expect(findNavMode(container)).toBe("full");
  pressAltB();

  expect(findNavMode(container)).toBe("rail");
  expect(preferences.read(NAV_RAIL_KEY)).toBe("rail");
  expect(within(findNav()).queryByRole("group", { name: "Sessions" })).toBeNull();
  pressAltB();

  expect(findNavMode(container)).toBe("full");
  expect(preferences.read(NAV_RAIL_KEY)).toBe("full");
  expect(within(findNav()).getByRole("group", { name: "Sessions" })).toBeTruthy();
});

test("the button at the nav's top collapses it, and the rail's shows it in full again", () => {
  const { container } = viewing();

  fireEvent.click(findButton("Collapse nav"));
  expect(findNavMode(container)).toBe("rail");
  expect(findButton("Expand nav").title).toBe("Expand nav (alt+b)");
  fireEvent.click(findButton("Expand nav"));

  expect(findNavMode(container)).toBe("full");
  expect(findButton("Collapse nav").title).toBe("Collapse nav (alt+b)");
});

test("a rail kept under orbit.navRail starts the nav as a rail", () => {
  const { container } = viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  expect(findNavMode(container)).toBe("rail");
});

test("the rail shows the brand, the workspace's badge, its items and the connection dot, each titled", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));
  const nav = findNav();

  expect(within(nav).getByRole("heading", { name: "Orbit" }).title).toBe("Orbit");
  expect(findButton("auth-service").textContent).toBe("AS");
  expect(findButton("auth-service").title).toBe("auth-service (alt+w)");
  expect(findButton("Sessions").title).toBe("Sessions (ctrl+p)");
  expect(findButton("Batches").title).toBe("Batches");
  expect(findButton("New session").title).toBe("New session");
  expect(findButton("Reports").title).toBe("Reports (ctrl+k)");
  expect(findButton("Theme").title).toBe("Theme: System");
  expect(within(nav).getByRole("img", { name: "connected" }).title).toBe("connected");
});

test("clicking the rail's Sessions opens the session picker, as ctrl+p does", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  fireEvent.click(findButton("Sessions"));

  expect(screen.getByRole("dialog", { name: "Sessions" })).toBeTruthy();
});

test("the rail's New session opens the session picker's name box", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  fireEvent.click(findButton("New session"));

  expect(screen.getByRole("textbox", { name: "Session name" })).toBeTruthy();
});

test("the rail's badge and Batches open the workspace picker, where the batches are", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  fireEvent.click(findButton("Batches"));
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
  press({ key: "Escape" });
  fireEvent.click(findButton("auth-service"));

  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("the rail's Theme steps the theme on, and Reports opens the reports", () => {
  const { preferences } = viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  fireEvent.click(findButton("Theme"));
  expect(preferences.read("orbit.theme")).toBe("light");
  expect(findButton("Reports").disabled).toBe(false);
  fireEvent.click(findButton("Reports"));

  expect(screen.getByRole("dialog", { name: "Reports" })).toBeTruthy();
});

test("before a session is viewed, the rail's Sessions and New session are disabled", () => {
  serve(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));
  press({ key: "Escape" });

  expect(findButton("Choose a workspace").textContent).toBe("+");
  expect(findButton("Sessions").disabled).toBe(true);
  expect(findButton("New session").disabled).toBe(true);
});

test("alt+b does nothing while a picker is open", () => {
  const { preferences, container } = serve();

  pressAltB();

  expect(findNavMode(container)).toBe("full");
  expect(preferences.read(NAV_RAIL_KEY)).toBeNull();
});

test("alt+b does nothing while typing", () => {
  const { container } = viewing();
  const prompt = screen.getByRole("textbox", { name: /^Prompt/ });

  fireEvent.keyDown(prompt, { key: "∫", code: "KeyB", altKey: true });

  expect(findNavMode(container)).toBe("full");
});

test("on a narrow window, where the nav is a drawer, alt+b does nothing and a kept rail shows in full", () => {
  const narrow = new FakeMedia({ [NARROWEST_QUERY]: true });
  const { container } = viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }), narrow);

  expect(findNavMode(container)).toBe("full");
  pressAltB();

  expect(findNavMode(container)).toBe("full");
  expect(within(findNav()).getByRole("group", { name: "Sessions" })).toBeTruthy();
});

test("the rail's icons are inert while the workspace picker is open", () => {
  serve(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  expect(findRailItems().hasAttribute("inert")).toBe(true);
});

test("the rail's icons are inert under the picker its badge opens, and take clicks once it closes", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  expect(findRailItems().hasAttribute("inert")).toBe(false);
  fireEvent.click(findButton("auth-service"));
  expect(findRailItems().hasAttribute("inert")).toBe(true);
  press({ key: "Escape" });

  expect(findRailItems().hasAttribute("inert")).toBe(false);
});

test("the rail's icons are inert while the reports cover the page with no picker open", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));

  fireEvent.click(findButton("Reports"));
  expect(screen.getByRole("dialog", { name: "Reports" })).toBeTruthy();

  expect(findRailItems().hasAttribute("inert")).toBe(true);
});

test("the rail's badge, Sessions, Batches and New session sit among its icons that a cover makes inert", () => {
  viewing(new FakePreferences({ [NAV_RAIL_KEY]: "rail" }));
  const items = findRailItems();

  for (const name of ["auth-service", "Sessions", "Batches", "New session"]) {
    expect(items.contains(findButton(name))).toBe(true);
  }
});
