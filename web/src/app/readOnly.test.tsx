/** The app's read-only views and orbits: making the session viewed active, and taking over. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for a `null` one. */
function receive(socket: Socket, payload: object, session: string | null = "old"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/**
 * The Catalog serving w1, its repository read-only if `readOnly`, with the sessions old and
 * new, `active` the open one, in the `state` it says.
 */
function catalog(active: string, readOnly = false, state = "idle"): object {
  return {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [
      {
        id: "w1",
        label: "mine",
        read_only: readOnly,
        sessions: [
          { id: "old", name: "old", active: active === "old", state: "idle" },
          { id: "new", name: "new", active: active === "new", state },
        ],
        agents: WORKSPACE_ROLES,
      },
    ],
  };
}

/** A Snapshot of the session old, live if `active`, with `extra` fields. */
function snapshot(active: boolean, extra: object = {}): object {
  return {
    type: "snapshot",
    session: { id: "old", name: "old" },
    active,
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: [],
    ...extra,
  };
}

/**
 * The app over fake sockets, its commands sent as c1, c2 and on, served `served` and shown the
 * Snapshot `shown` of the session old.
 */
function viewing(served: object = catalog("new"), shown: object = snapshot(false)): Socket {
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
  receive(socket, served, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, shown);
  return socket;
}

/** Press the key `key` on `target`. */
function press(key: string, target: Element = document.body): void {
  act(() => {
    fireEvent.keyDown(target, { key });
  });
}

/** The prompt's box. */
function box(): HTMLTextAreaElement {
  return screen.getByRole("textbox", { name: /^Prompt/ }) as HTMLTextAreaElement;
}

/** Jump to the prompt and press `enter` in it, holding `text`. */
function submit(text = ""): void {
  press("i");
  act(() => {
    fireEvent.change(box(), { target: { value: text } });
  });
  press("Enter", box());
}

/** The commands sent but for the Hello, the Watches and the Attach. */
function sent(socket: Socket): object[] {
  return socket()
    .commands()
    .map(({ payload }) => payload)
    .filter((payload) => !["attach", "hello", "watch"].includes(payload.type));
}

/** The modal showing, if one is. */
function findModal(): HTMLElement | null {
  return screen.queryByRole("alertdialog");
}

/** Click the button `name` of the modal showing. */
function choose(name: string): void {
  fireEvent.click(screen.getByRole("button", { name }));
}

test("viewing old read-only, enter on the prompt asks to make it the active session", () => {
  viewing();

  submit();

  expect(box().placeholder).toBe("Press i to talk to planner, esc to stop typing");
  expect(findModal()?.textContent).toContain("Not the active session");
  expect(findModal()?.textContent).toContain(
    "old is a read-only view; new is the active session, which runs work.",
  );
});

test("viewing old read-only, the banner's Make active opens the offer enter opens", () => {
  viewing();

  const banner = document.querySelector(".banner.viewing") as HTMLElement;
  fireEvent.click(within(banner).getByRole("button", { name: "Make active" }));

  expect(findModal()?.textContent).toContain("Not the active session");
});

test("making it the active session sends ActivateSession for old", () => {
  const socket = viewing();
  submit("hello");

  choose("Make this the active session");

  expect(sent(socket)).toEqual([{ type: "activate_session", session: "old" }]);
  expect(findModal()).toBeNull();
});

test("just looking sends nothing", () => {
  const socket = viewing();
  submit();

  choose("Just look");

  expect(sent(socket)).toEqual([]);
  expect(findModal()).toBeNull();
});

test("esc in the offer just looks", () => {
  const socket = viewing();
  submit();

  press("Escape");

  expect(sent(socket)).toEqual([]);
  expect(findModal()).toBeNull();
});

test("enter in the offer picks its first choice, making the session active", () => {
  const socket = viewing();
  submit();

  press("Enter");

  expect(sent(socket)).toEqual([{ type: "activate_session", session: "old" }]);
});

test("while the active session runs, the offer only lets you look", () => {
  viewing(catalog("new", false, "running"));

  submit();

  expect(findModal()?.textContent).toContain("new is running");
  expect(screen.queryByRole("button", { name: "Make this the active session" })).toBeNull();
});

test("enter in an offer that only lets you look sends nothing", () => {
  const socket = viewing(catalog("new", false, "running"));
  submit();

  press("Enter");

  expect(sent(socket)).toEqual([]);
  expect(findModal()).toBeNull();
});

test("after the Snapshot for the now-open session, enter sends the prompt again", () => {
  const socket = viewing();
  submit();
  choose("Make this the active session");

  receive(socket, snapshot(true));
  submit("hello");

  expect(findModal()).toBeNull();
  expect(sent(socket).at(-1)).toEqual({ type: "send_message", agent: "planner", text: "hello" });
});

test("a Snapshot making the session viewed live closes the offer", () => {
  const socket = viewing();
  submit();

  receive(socket, snapshot(true));

  expect(findModal()).toBeNull();
});

test("a Snapshot keeping the session viewed read-only keeps the offer", () => {
  const socket = viewing();
  submit();

  receive(socket, snapshot(false));

  expect(findModal()?.textContent).toContain("Not the active session");
});

test("a refused activation shows its reason in the conversation", () => {
  const socket = viewing();
  submit();
  choose("Make this the active session");
  const activated = socket().commands().at(-1);

  receive(
    socket,
    {
      type: "command_refused",
      command_id: activated?.command_id,
      code: "busy",
      message: "Can't switch: tasks are running. Press ctrl+s to stop them.",
    },
    null,
  );

  expect(screen.getByRole("region", { name: /^Conversation/ }).textContent).toContain(
    "Can't switch: tasks are running. Press ctrl+s to stop them.",
  );
});

test("OwnershipOffered opens the takeover modal, and take over sends take=true", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));

  receive(socket, { type: "ownership_offered" });
  expect(findModal()?.textContent).toContain("The repository is free");
  choose("take over");

  expect(sent(socket)).toEqual([{ type: "take_ownership", take: true }]);
  expect(findModal()).toBeNull();
});

test("staying read-only sends take=false", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));
  receive(socket, { type: "ownership_offered" });

  choose("stay read-only");

  expect(sent(socket)).toEqual([{ type: "take_ownership", take: false }]);
});

test("esc in the takeover modal stays read-only", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));
  receive(socket, { type: "ownership_offered" });

  press("Escape");

  expect(sent(socket)).toEqual([{ type: "take_ownership", take: false }]);
  expect(findModal()).toBeNull();
});

test("y takes the repository over and n stays read-only", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { ownership_offered: true }));
  press("y");
  receive(socket, { type: "ownership_offered" });
  press("n");

  expect(sent(socket)).toEqual([
    { type: "take_ownership", take: true },
    { type: "take_ownership", take: false },
  ]);
});

test("a Snapshot with ownership_offered opens the takeover modal on joining", () => {
  viewing(catalog("old", true), snapshot(true, { read_only: true, ownership_offered: true }));

  expect(findModal()?.textContent).toContain("The orbit that owned this repository has gone.");
});

test("a refused answer asks again", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { ownership_offered: true }));
  choose("take over");
  const answered = socket().commands().at(-1);

  receive(
    socket,
    { type: "command_refused", command_id: answered?.command_id, code: "invalid", message: "x" },
    null,
  );

  expect(findModal()?.textContent).toContain("The repository is free");
});

test("OwnershipTaken clears read-only and closes the offer", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));
  receive(socket, { type: "ownership_offered" });

  receive(socket, { type: "ownership_taken" });

  expect(findModal()).toBeNull();
  expect(box().labels?.[0]?.textContent).toBe("Prompt · planner");
});

test("OwnershipDeclined closes the offer, staying read-only", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));
  receive(socket, { type: "ownership_offered" });

  receive(socket, { type: "ownership_declined" });

  expect(findModal()).toBeNull();
  expect(box().labels?.[0]?.textContent).toBe("Prompt · planner · read-only");
});

test("ownership events of another workspace are left alone", () => {
  const socket = viewing(catalog("old", true), snapshot(true, { read_only: true }));
  seq += 1;
  const elsewhere = { seq, session: "s9", workspace: "w9" };

  act(() => socket().receive({ ...elsewhere, payload: { type: "ownership_offered" } }));
  act(() => socket().receive({ ...elsewhere, payload: { type: "ownership_taken" } }));
  act(() => socket().receive({ ...elsewhere, payload: { type: "ownership_declined" } }));

  expect(findModal()).toBeNull();
  expect(box().labels?.[0]?.textContent).toBe("Prompt · planner · read-only");
});

test("a Snapshot saying read-only makes the workspace read-only", () => {
  viewing(catalog("old", false), snapshot(true, { read_only: true }));

  expect(box().labels?.[0]?.textContent).toBe("Prompt · planner · read-only");
});

test("a Snapshot saying not read-only clears the workspace's read-only", () => {
  viewing(catalog("old", true), snapshot(true, { read_only: false }));

  expect(box().labels?.[0]?.textContent).toBe("Prompt · planner");
});
