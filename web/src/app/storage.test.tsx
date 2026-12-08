/** A session halted because storage failed, in the app: its modal and banner, retried and lifted. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { HALT_TITLE } from "../view/storage";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/** The app over fake sockets, viewing s1 on w1, its Snapshot with `extra`. */
function viewing(extra: object = {}): Socket {
  const fakes = fakeDeps();
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const workspaces = [
    {
      id: "w1",
      label: "mine",
      sessions: [{ id: "s1", name: "today", active: true }],
      agents: WORKSPACE_ROLES,
    },
  ];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return socket;
}

const EVENT_LOG =
  "Orbit stopped this session: saving the event log to /s/orbit.db failed.\n" +
  "The error (disk full): database or disk is full";

const STILL_FULL =
  "Orbit stopped this session: saving the review count to /s/orbit.db failed.\n" +
  "The error (disk full): database or disk is full";

const EVENT_LOG_STATUS = "Session stopped: event log failed; see the transcript";

/** Have `socket` receive the error halting s1 for `explanation`, coded `code`. */
function halt(socket: Socket, explanation = EVENT_LOG, code = "storage_failed"): void {
  receive(socket, { type: "error_occurred", code, message: explanation });
}

/** Press `key` on the page. */
function press(key: string): void {
  fireEvent.keyDown(document.body, { key });
}

/** The halt's modal, if it shows. */
function findModal(): HTMLElement | null {
  return screen.queryByRole("alertdialog", { name: HALT_TITLE });
}

/** The words of the red banner over the composer saying the session halted, if it shows. */
function findStatus(): HTMLElement | null {
  return document.querySelector(".banner.halt .banner-text");
}

/** The ids of the `ResumeStorage`s the app sent on `socket`, in order. */
function listRetries(socket: Socket): string[] {
  return socket()
    .commands()
    .filter((envelope) => envelope.payload.type === "resume_storage")
    .map((envelope) => envelope.command_id);
}

test("a halting error opens the modal on its explanation and shows the red banner", () => {
  const socket = viewing();
  halt(socket);

  expect(findModal()?.textContent).toContain("database or disk is full");
  expect(findModal()?.textContent).toContain("enter try again · esc close");
  expect(findStatus()?.textContent).toBe(EVENT_LOG_STATUS);
});

test("j and k scroll the modal's explanation, and so do the arrows", () => {
  halt(viewing());

  const text = findModal()?.querySelector(".why-text") as HTMLElement;
  text.style.lineHeight = "20px";
  press("j");
  expect(text.scrollTop).toBe(20);
  press("ArrowDown");
  expect(text.scrollTop).toBe(40);
  press("k");
  expect(text.scrollTop).toBe(20);
  press("ArrowUp");
  expect(text.scrollTop).toBe(0);
});

test("enter sends ResumeStorage, and a refusal for the halt keeps the modal with its reason", () => {
  const socket = viewing();
  halt(socket);
  press("Enter");

  const [retry = ""] = listRetries(socket);
  expect(retry).not.toBe("");
  receive(
    socket,
    { type: "command_refused", command_id: retry, code: "storage_failed", message: STILL_FULL },
    null,
  );
  expect(findModal()?.textContent).toContain("saving the review count");
  expect(findStatus()?.textContent).toBe(
    "Session stopped: review count failed; see the transcript",
  );
});

test("esc closes the modal and the banner stays", () => {
  const socket = viewing();
  halt(socket);
  press("Escape");

  expect(findModal()).toBeNull();
  expect(findStatus()?.textContent).toBe(EVENT_LOG_STATUS);
});

test("a command refused for the halt opens the closed modal again", () => {
  const socket = viewing();
  halt(socket);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  receive(
    socket,
    { type: "command_refused", command_id: "x1", code: "storage_failed", message: STILL_FULL },
    null,
  );

  expect(findModal()?.textContent).toContain("saving the review count");
});

test("a Snapshot with a storage halt opens the modal on joining", () => {
  viewing({ storage_halt: EVENT_LOG });

  expect(findModal()?.textContent).toContain("database or disk is full");
  expect(findStatus()?.textContent).toBe(EVENT_LOG_STATUS);
});

test("the Try again button sends ResumeStorage, and its acceptance lifts the halt", () => {
  const socket = viewing();
  halt(socket);
  fireEvent.click(within(findModal() as HTMLElement).getByRole("button", { name: "Try again" }));

  const [retry = ""] = listRetries(socket);
  receive(socket, { type: "command_accepted", command_id: retry }, null);
  expect(findModal()).toBeNull();
  expect(findStatus()).toBeNull();
});

test("the banner's Try again sends ResumeStorage, with the modal closed, lifting the halt", () => {
  const socket = viewing();
  halt(socket);
  press("Escape");
  const banner = document.querySelector(".banner.halt") as HTMLElement;
  expect(banner.classList.contains("error")).toBe(true);

  fireEvent.click(within(banner).getByRole("button", { name: "Try again" }));

  const [retry = ""] = listRetries(socket);
  expect(retry).not.toBe("");
  receive(socket, { type: "command_accepted", command_id: retry }, null);
  expect(findStatus()).toBeNull();
});

test("with the link down too, the link's banner shows over the halt's", () => {
  const socket = viewing();
  halt(socket);
  press("Escape");

  act(() => socket().closeWith(1006));

  const banners = [...document.querySelectorAll(".banner")].map((banner) => banner.className);
  expect(banners).toEqual(["banner link warn", "banner halt error"]);
});

test("a Snapshot without a storage halt lifts it", () => {
  const socket = viewing();
  halt(socket);
  press("Escape");
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, storage_halt: null });

  expect(findStatus()).toBeNull();
});

test("an error coded otherwise halts nothing", () => {
  halt(viewing(), "Saving failed.", "save_failed");

  expect(findModal()).toBeNull();
  expect(findStatus()).toBeNull();
});

test("a storage error of another session halts nothing", () => {
  const socket = viewing();
  receive(socket, { type: "error_occurred", code: "storage_failed", message: EVENT_LOG }, "s9");

  expect(findModal()).toBeNull();
  expect(findStatus()).toBeNull();
});
