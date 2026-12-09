/** The page's columns in the app: the nav's pill, Reports, Theme and Disconnect, and the drawers. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type ReactNode, StrictMode } from "react";
import { FakeMedia, FakePreferences, type FakeSocket, fakeDeps } from "../testing/fakes";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

const DARK = "(prefers-color-scheme: dark)";
const NARROW = "(width < 1100px)";
const NARROWEST = "(width < 760px)";

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/**
 * The app over fake sockets, keeping its theme in `preferences` and asking `media`, unopened,
 * rendered inside what `wrap` puts around it.
 */
function openApp(
  preferences = new FakePreferences(),
  media = new FakeMedia(),
  wrap: (app: ReactNode) => ReactNode = (app) => app,
): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(
    wrap(
      <App
        startLink={start}
        clock={fakes.clock}
        newId={() => "c1"}
        preferences={preferences}
        media={media}
      />,
    ),
  );
  return () => fakes.sockets.last;
}

/** The app as `openApp` opens it, welcomed and listing w1, whose active session is s1. */
function openWelcomed(preferences?: FakePreferences, media?: FakeMedia): Socket {
  const socket = openApp(preferences, media);
  greetApp(socket);
  return socket;
}

/** Have `socket` open, welcome the app and list w1, whose active session is s1. */
function greetApp(socket: Socket): void {
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const workspaces = [
    { id: "w1", label: "mine", sessions: [{ id: "s1", name: "today", active: true }] },
  ];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
}

/** The app as `welcomed` opens it, viewing s1 picked by keys. */
function viewing(preferences?: FakePreferences, media?: FakeMedia): Socket {
  const socket = openWelcomed(preferences, media);
  pickSession(socket);
  return socket;
}

/** Have the app pick s1 by keys, and `socket` send its Snapshot. */
function pickSession(socket: Socket): void {
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
}

/** The nav. */
function findNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Workspaces and sessions" });
}

/** The nav's button named `name`. */
function findNavButton(name: string | RegExp): HTMLButtonElement {
  return within(findNav()).getByRole("button", { name }) as HTMLButtonElement;
}

/** The theme the page shows. */
function readShownTheme(): string | undefined {
  return document.documentElement.dataset.theme;
}

/** The page's columns. */
function findColumns(): HTMLElement {
  return document.querySelector(".app") as HTMLElement;
}

test("a stored dark choice shows the dark theme", () => {
  openApp(new FakePreferences({ "orbit.theme": "dark" }));

  expect(readShownTheme()).toBe("dark");
  expect(findNavButton(/^Theme/).textContent).toBe("ThemeDark");
});

test("Theme cycles the choice, keeping each: system, then light", () => {
  const preferences = new FakePreferences({ "orbit.theme": "dark" });
  openApp(preferences, new FakeMedia({ [DARK]: true }));

  fireEvent.click(findNavButton(/^Theme/));
  expect(preferences.read("orbit.theme")).toBe("system");
  expect(readShownTheme()).toBe("dark");
  expect(findNavButton(/^Theme/).textContent).toBe("ThemeSystem");

  fireEvent.click(findNavButton(/^Theme/));
  expect(preferences.read("orbit.theme")).toBe("light");
  expect(readShownTheme()).toBe("light");
});

test("with the system's theme chosen, the page follows the system's changing", () => {
  const media = new FakeMedia();
  openApp(new FakePreferences({ "orbit.theme": "bogus" }), media);
  expect(readShownTheme()).toBe("light");

  act(() => media.set(DARK, true));
  expect(readShownTheme()).toBe("dark");

  act(() => media.set(DARK, false));
  expect(readShownTheme()).toBe("light");
});

test("with no choice stored on a dark system, the first theme shown is dark, never light", () => {
  delete document.documentElement.dataset.theme;
  const observer = new MutationObserver(() => {});
  observer.observe(document.documentElement, {
    attributeFilter: ["data-theme"],
    attributeOldValue: true,
  });

  openApp(new FakePreferences(), new FakeMedia({ [DARK]: true }));
  const records = observer.takeRecords();
  observer.disconnect();
  // Each record keeps the value before its write, so the next record's says what it wrote.
  const shown = [...records.slice(1).map((record) => record.oldValue), readShownTheme()];

  expect(shown[0]).toBe("dark");
  expect(shown).not.toContain("light");
});

test("a light choice ignores the system's theme", () => {
  const media = new FakeMedia({ [DARK]: true });
  openApp(new FakePreferences({ "orbit.theme": "light" }), media);

  act(() => media.set(DARK, true));

  expect(readShownTheme()).toBe("light");
  expect(media.watchers.get(DARK)?.size ?? 0).toBe(0);
});

test("the pill says connecting, connected, then reconnecting as the link goes", () => {
  const socket = openApp();
  expect(within(findNav()).getByText("connecting…").className).toBe("pill warn");

  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  expect(within(findNav()).getByText("connected").className).toBe("pill ok");

  act(() => socket().closeWith(1006));
  expect(within(findNav()).getByText("reconnecting…").className).toBe("pill warn");
});

test("the pill says disconnected once the link ends", () => {
  const socket = openApp();
  act(() => socket().open());

  act(() => socket().closeWith(1000, "x"));

  expect(within(findNav()).getByText("disconnected").className).toBe("pill error");
});

test("the nav's Disconnect closes the link and shows the disconnected page alone", () => {
  const socket = openWelcomed();
  const linked = socket();

  fireEvent.click(findNavButton("Disconnect"));

  expect(linked.closed).toBe(true);
  expect(screen.getByText("Disconnected from the control plane.")).toBeTruthy();
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(findColumns()).toBeNull();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Orbit");
});

test("the nav's Reports is disabled until a session is viewed, then lists the reports", () => {
  const socket = openWelcomed();
  expect(findNavButton("Reports").disabled).toBe(true);

  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
  fireEvent.click(findNavButton("Reports"));

  expect(socket().commands().at(-1)?.payload).toEqual({ type: "list_reports" });
  expect(findNavButton("Reports").title).toBe("ctrl+k");
});

test("the top bar no longer holds a Reports button", () => {
  viewing();

  const toolbar = screen.getByRole("toolbar", { name: "Actions" });
  expect(within(toolbar).queryByRole("button", { name: "Reports" })).toBeNull();
});

test("the sidebar fills the right panel, closed in the columns while there's none", () => {
  const socket = openWelcomed();
  expect(findColumns().dataset.panel).toBe("closed");

  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" } });
  expect(screen.getByRole("complementary", { name: "Sidebar" }).className).toBe("panel");
  expect(findColumns().dataset.panel).toBe("open");

  fireEvent.keyDown(document.body, { key: "b", ctrlKey: true, code: "KeyB" });
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
  expect(findColumns().dataset.panel).toBe("closed");
});

test("loading below 1100px hides the sidebar, and ctrl+b shows it", () => {
  viewing(undefined, new FakeMedia({ [NARROW]: true }));
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();

  fireEvent.keyDown(document.body, { key: "b", ctrlKey: true, code: "KeyB" });

  expect(screen.getByRole("complementary", { name: "Sidebar" })).toBeTruthy();
});

test("resizing below 1100px hides the sidebar shown, and back above leaves it hidden", () => {
  const media = new FakeMedia();
  viewing(undefined, media);
  expect(screen.getByRole("complementary", { name: "Sidebar" })).toBeTruthy();

  act(() => media.set(NARROW, true));
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();

  act(() => media.set(NARROW, true));
  act(() => media.set(NARROW, false));
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
});

test("reconnecting below 1100px hides the sidebar again, as a reload does", () => {
  const socket = viewing(undefined, new FakeMedia({ [NARROW]: true }));
  fireEvent.click(findNavButton("Disconnect"));
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));

  greetApp(socket);
  pickSession(socket);

  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
});

test("reconnecting above 1100px shows the sidebar", () => {
  const socket = viewing();
  fireEvent.keyDown(document.body, { key: "b", ctrlKey: true, code: "KeyB" });
  fireEvent.click(findNavButton("Disconnect"));
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));

  greetApp(socket);
  pickSession(socket);

  expect(screen.getByRole("complementary", { name: "Sidebar" })).toBeTruthy();
});

test("loading below 1100px in StrictMode hides the sidebar, and narrowing twice keeps it hidden", () => {
  const media = new FakeMedia({ [NARROW]: true });
  const socket = openApp(undefined, media, (app) => <StrictMode>{app}</StrictMode>);
  greetApp(socket);
  pickSession(socket);
  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();

  act(() => {
    media.set(NARROW, true);
    media.set(NARROW, true);
  });

  expect(screen.queryByRole("complementary", { name: "Sidebar" })).toBeNull();
});

test("a wide window has no menu button, its nav no drawer", () => {
  openWelcomed();

  expect(screen.queryByRole("button", { name: "Menu" })).toBeNull();
  expect(findColumns().dataset.nav).toBe("closed");
});

/** The menu button, there while the window is narrowest. */
function findMenuButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Menu" }) as HTMLButtonElement;
}

test("below 760px the menu button opens the nav as a drawer, and again closes it", () => {
  openWelcomed(undefined, new FakeMedia({ [NARROWEST]: true }));
  expect(findMenuButton().getAttribute("aria-expanded")).toBe("false");
  expect(findColumns().dataset.nav).toBe("closed");

  fireEvent.click(findMenuButton());
  expect(findColumns().dataset.nav).toBe("open");
  expect(findMenuButton().getAttribute("aria-expanded")).toBe("true");
  expect(findMenuButton().getAttribute("aria-controls")).toBe(findNav().id);

  fireEvent.click(findMenuButton());
  expect(findColumns().dataset.nav).toBe("closed");
});

test("a click beside the open drawer closes it", () => {
  openWelcomed(undefined, new FakeMedia({ [NARROWEST]: true }));
  fireEvent.click(findMenuButton());

  fireEvent.click(document.querySelector(".scrim") as HTMLElement);

  expect(findColumns().dataset.nav).toBe("closed");
  expect(document.querySelector(".scrim")).toBeNull();
});

test("picking an item in the open drawer closes it", () => {
  const preferences = new FakePreferences();
  openWelcomed(preferences, new FakeMedia({ [NARROWEST]: true }));
  fireEvent.click(findMenuButton());

  fireEvent.click(findNavButton(/^Theme/));

  expect(findColumns().dataset.nav).toBe("closed");
  expect(preferences.read("orbit.theme")).toBe("light");
});

test("picking from the nav's lists in the open drawer closes it and opens the picker", () => {
  viewing(undefined, new FakeMedia({ [NARROWEST]: true }));
  fireEvent.click(findMenuButton());

  fireEvent.click(within(findNav()).getByTitle("Switch workspace (alt+w)"));

  expect(findColumns().dataset.nav).toBe("closed");
  expect(screen.getByRole("dialog", { name: "Workspaces" })).toBeTruthy();
});

test("picking from a row's menu in the open drawer closes it and carries out the item", () => {
  viewing(undefined, new FakeMedia({ [NARROWEST]: true }));
  fireEvent.click(findMenuButton());

  fireEvent.click(findNavButton("Actions for today"));
  fireEvent.click(within(findNav()).getByRole("menuitem", { name: "Rename" }));

  expect(findColumns().dataset.nav).toBe("closed");
  expect((screen.getByRole("textbox", { name: "Session name" }) as HTMLInputElement).value).toBe(
    "today",
  );
});
