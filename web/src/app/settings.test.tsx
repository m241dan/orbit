/** The settings chips in the composer and the pickers `ctrl+o`, `ctrl+l`, `ctrl+y` and `ctrl+e` open. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { CommandEnvelope } from "../protocol";
import { type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 0;

/** Have `socket` receive `payload`, an event of s1 on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

const CHOICES = {
  model_choices: ["fable", "sonnet", "custom"],
  model_ids: { fable: "claude-fable-5-1", sonnet: "claude-sonnet-5-5", custom: "custom" },
};

const SNAPSHOT = {
  ...CHOICES,
  settings: { model: "fable", workspace_level: "read", web: true },
  role_settings: { architect: { model: "sonnet", effort: "high" } },
  planner_depth: null,
  planner_depth_in_effect: "product",
  planner_depth_default: "product",
};

/** The app over fake sockets viewing s1 on w1, its Snapshot with `extra`, and its socket. */
function viewing(extra: object = SNAPSHOT): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  let id = 0;
  render(<App startLink={start} clock={fakes.clock} newId={() => `c${++id}`} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const session = { id: "s1", name: "today", active: true };
  const workspaces = [{ id: "w1", label: "mine", sessions: [session], agents: WORKSPACE_ROLES }];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session, ...extra });
  return socket;
}

/** Press `ctrl` with `letter` on `target`, the page by default. */
function ctrl(letter: string, target: Element = document.body): void {
  fireEvent.keyDown(target, { key: letter, code: `Key${letter.toUpperCase()}`, ctrlKey: true });
}

/** Press `key` on what has focus, the page if nothing does. */
function press(key: string): void {
  fireEvent.keyDown(document.activeElement ?? document.body, { key });
}

/** The settings chips in the composer. */
function listChips(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>(".chip-anchor > .chip")];
}

/** What the settings chips say, between dots. */
function line(): string {
  return listChips()
    .map((chip) => chip.textContent)
    .join(" · ");
}

/** The settings picker titled `title`. */
function picker(title: string): HTMLElement {
  return screen.getByRole("dialog", { name: title });
}

/** What each option of the picker titled `title` says. */
function options(title: string): string[] {
  return within(picker(title))
    .getAllByRole("button")
    .map((button) => button.textContent ?? "");
}

/** The commands of type `type` `socket` sent, by payload. */
function sent(socket: Socket, type: string): CommandEnvelope["payload"][] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((payload) => payload.type === type);
}

/** Show the tab labelled `label`. */
function showTab(label: string): void {
  fireEvent.click(screen.getByRole("tab", { name: label }));
}

test("the settings chips show the planner's settings and depth on the planner's tab", () => {
  viewing();

  expect(line()).toBe("model fable · depth product · new tasks read + web");
});

test("on the architect's tab the chips show the architect's settings, its effort, no depth", () => {
  viewing();

  showTab("architect");

  expect(line()).toBe("model sonnet · effort high · new tasks read + web");
});

test("on the planner's tab ctrl+o lists the model choices, their ids muted where they differ", () => {
  viewing();
  showTab("planner");

  ctrl("o");

  expect(options("Model")).toEqual([
    "default",
    "fable  claude-fable-5-1",
    "sonnet  claude-sonnet-5-5",
    "custom",
  ]);
  const ids = picker("Model").querySelectorAll(".model-id");
  expect([...ids].map((id) => id.textContent)).toEqual([
    "  claude-fable-5-1",
    "  claude-sonnet-5-5",
  ]);
  expect(within(picker("Model")).getByRole("button", { current: true }).textContent).toMatch(
    /^fable/,
  );
});

test("picking sonnet sends UpdateSettings for the planner with that model", () => {
  const socket = viewing();

  ctrl("o");
  press("j");
  press("Enter");

  expect(sent(socket, "update_settings")).toEqual([
    {
      type: "update_settings",
      role: "planner",
      settings: { model: "sonnet", workspace_level: "read", web: true, effort: null },
    },
  ]);
  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
});

test("on the architect's tab the model picked is the architect's", () => {
  const socket = viewing();
  showTab("architect");

  ctrl("o");
  fireEvent.click(within(picker("Model")).getByRole("button", { name: /^fable/ }));

  expect(sent(socket, "update_settings")).toEqual([
    {
      type: "update_settings",
      role: "architect",
      settings: { model: "fable", workspace_level: "read", web: true, effort: "high" },
    },
  ]);
});

test("ctrl+l picking write keeps web access in what it sends", () => {
  const socket = viewing({ ...SNAPSHOT, settings: { workspace_level: "read", web: false } });

  ctrl("l");
  expect(options("Tool access")).toEqual([
    "none: orbit's tools only",
    "read: read and search the workspace",
    "write: also edit files, but run no commands",
    "shell: also run commands",
  ]);
  press("j");
  press("Enter");

  expect(sent(socket, "update_settings")).toEqual([
    {
      type: "update_settings",
      role: "planner",
      settings: { model: null, workspace_level: "write", web: false, effort: null },
    },
  ]);
});

test("ctrl+y picking high sends the effort", () => {
  const socket = viewing();

  ctrl("y");
  expect(options("Effort")).toEqual(["unset", "low", "medium", "high", "xhigh", "max"]);
  press("down");
  press("down");
  press("down");
  press("down");
  press("up");
  press("k");
  press("j");
  press("Enter");

  expect(sent(socket, "update_settings")).toEqual([
    {
      type: "update_settings",
      role: "planner",
      settings: { model: "fable", workspace_level: "read", web: true, effort: "high" },
    },
  ]);
});

test("ctrl+e picking technical sends SetPlannerDepth, on any tab", () => {
  const socket = viewing();
  showTab("architect");

  ctrl("e");
  expect(options("Depth")).toEqual([
    "default (product)",
    "technical",
    "behaviour",
    "product",
    "auto",
  ]);
  press("j");
  press("Enter");

  expect(sent(socket, "set_planner_depth")).toEqual([
    { type: "set_planner_depth", depth: "technical" },
  ]);
});

test("esc closes a picker, sending nothing", () => {
  const socket = viewing();

  ctrl("o");
  press("Escape");

  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
  expect(sent(socket, "update_settings")).toEqual([]);
});

test("SettingsChanged updates the chips, and PlannerDepthChanged its depth", () => {
  const socket = viewing();

  receive(socket, {
    type: "settings_changed",
    role: "planner",
    settings: { model: "sonnet", workspace_level: "shell", web: false, effort: "max" },
    ...CHOICES,
  });
  receive(socket, {
    type: "planner_depth_changed",
    depth: "technical",
    in_effect: "technical",
    default: "product",
  });

  expect(line()).toBe("model sonnet · effort max · depth technical · new tasks shell");
});

test("a PlannerDepthChanged of another session leaves the depth as it was", () => {
  const socket = viewing();

  receive(socket, { type: "planner_depth_changed", depth: "auto", in_effect: "auto" }, "s9");

  expect(line()).toContain("depth product");
});

test("while typing, ctrl+y and ctrl+e open no pickers, but ctrl+o does", () => {
  viewing();
  press("i");
  const box = screen.getByRole("textbox");

  ctrl("y", box);
  ctrl("e", box);
  expect(screen.queryByRole("dialog")).toBeNull();

  ctrl("o", box);
  expect(picker("Model")).toBeTruthy();
  expect(document.activeElement?.textContent).toMatch(/^fable/);
});

test("each settings chip's title names its setting and its key", () => {
  viewing({ ...SNAPSHOT, settings: { effort: "low" } });

  expect(listChips().map((chip) => chip.title)).toEqual([
    "Model (ctrl+o)",
    "Effort (ctrl+y)",
    "Depth (ctrl+e)",
    "New tasks' tools (ctrl+l)",
  ]);
});

test("clicking each settings chip opens its picker", () => {
  viewing({ ...SNAPSHOT, settings: { effort: "low" } });

  const titles = listChips().map((_, index) => {
    fireEvent.click(listChips()[index] as HTMLElement);
    const title = screen.getByRole("dialog").querySelector("h2")?.textContent;
    press("Escape");
    return title;
  });

  expect(titles).toEqual(["Model", "Effort", "Depth", "Tool access"]);
});

test("clicking the model chip opens the Model picker as a menu at the chip, as ctrl+o does", () => {
  const socket = viewing();
  const model = listChips()[0] as HTMLElement;

  fireEvent.click(model);

  expect(model.parentElement?.contains(picker("Model"))).toBe(true);
  fireEvent.click(within(picker("Model")).getByRole("button", { name: /^sonnet/ }));
  expect(sent(socket, "update_settings")).toEqual([
    {
      type: "update_settings",
      role: "planner",
      settings: { model: "sonnet", workspace_level: "read", web: true, effort: null },
    },
  ]);
});

test("a picker whose setting has no chip opens at the end of the chips", () => {
  viewing();

  ctrl("y");

  const anchor = picker("Effort").parentElement as HTMLElement;
  expect(anchor.className).toBe("chip-anchor");
  expect(anchor.querySelector(".chip")).toBeNull();
});

test("a refused UpdateSettings shows in the conversation", () => {
  const socket = viewing();

  ctrl("y");
  press("Enter");
  const [command] = socket().commands().slice(-1);
  receive(
    socket,
    { type: "command_refused", command_id: command?.command_id, code: "invalid", message: "No." },
    null,
  );

  expect(screen.getByText("No.")).toBeTruthy();
});

test("clicking the recipient chip closes the open picker, picking nothing for the planner", () => {
  const socket = viewing();
  ctrl("o");

  fireEvent.click(document.querySelector(".chip.recipient") as HTMLElement);
  press("Enter");

  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
  expect(sent(socket, "update_settings")).toEqual([]);
});

test("showing another tab closes the open picker, picking nothing for the planner", () => {
  const socket = viewing();
  ctrl("o");

  showTab("architect");
  press("Enter");

  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
  expect(sent(socket, "update_settings")).toEqual([]);
});

test("a click outside the open picker, in the text box, closes it", () => {
  viewing();
  ctrl("o");

  fireEvent.pointerDown(screen.getByRole("textbox"));

  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
});

test("a click inside the open picker leaves it open", () => {
  viewing();
  ctrl("o");

  fireEvent.pointerDown(within(picker("Model")).getByRole("heading"));

  expect(picker("Model")).toBeTruthy();
});

test("focus leaving the open picker closes it, and moving within it doesn't", () => {
  viewing();
  ctrl("o");
  const [first, second] = within(picker("Model")).getAllByRole("button");

  fireEvent.blur(first as HTMLElement, { relatedTarget: second });
  expect(picker("Model")).toBeTruthy();
  fireEvent.blur(second as HTMLElement, { relatedTarget: null });
  expect(picker("Model")).toBeTruthy();

  fireEvent.blur(second as HTMLElement, { relatedTarget: screen.getByRole("textbox") });
  expect(screen.queryByRole("dialog", { name: "Model" })).toBeNull();
});
