/** The workspace picker's rows, their remove buttons, note and hint. */

import { fireEvent, render, screen, within } from "@testing-library/react";
import type { AgentRef, BatchSummary, WorkspaceCloning } from "../protocol";
import type { Workspace } from "../state/app";
import { findHue } from "../view/nav";
import { WorkspacePicker } from "./WorkspacePicker";

const WORKSPACES: Workspace[] = [
  {
    id: "w1",
    label: "one",
    path: "/src/one",
    readOnly: false,
    managed: false,
    sessions: [],
    agents: [],
    mappedSkills: [],
  },
  {
    id: "w2",
    label: "two",
    path: null,
    readOnly: true,
    managed: false,
    sessions: [],
    agents: [],
    mappedSkills: [],
  },
];

function shown(onWorkspace = false, note: string | null = null) {
  const calls = { onPick: vi.fn(), onRemove: vi.fn(), onHighlight: vi.fn() };
  render(
    <WorkspacePicker
      workspaces={WORKSPACES}
      cloning={[]}
      agents={[]}
      highlighted={1}
      note={note}
      onWorkspace={onWorkspace}
      onPick={calls.onPick}
      onRemove={calls.onRemove}
      onHighlight={calls.onHighlight}
    />,
  );
  return calls;
}

const CLONING: WorkspaceCloning = {
  type: "workspace_cloning",
  url: "https://x/y.git",
  name: "y",
  phase: "Receiving",
  percent: 42,
};

const SWEEP: BatchSummary = { name: "sweep", state: "running", repos: [], spec: { name: "sweep" } };
const CODER: AgentRef = {
  agent_id: "a1",
  role: "coder",
  session: "s1",
  task_id: "t1",
  workspace: "w1",
};

/** A callback doing nothing. */
const NOTHING = () => undefined;

/** The picker with a clone under way, a batch, and an agent running in the workspace w1. */
function showBusy(): void {
  render(
    <WorkspacePicker
      workspaces={WORKSPACES}
      cloning={[CLONING]}
      batches={[SWEEP]}
      agents={[CODER]}
      highlighted={0}
      note={null}
      onWorkspace={false}
      onPick={NOTHING}
      onRemove={NOTHING}
      onHighlight={NOTHING}
    />,
  );
}

test("each workspace is a row, the highlighted one marked", () => {
  shown();

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  const rows = within(dialog)
    .getAllByRole("listitem")
    .map((item) => within(item).getAllByRole("button")[0]);
  expect(rows.map((row) => row?.textContent)).toEqual([
    "one · /src/one",
    "two · read-only",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
  expect(rows[1]?.getAttribute("aria-current")).toBe("true");
  expect(rows[0]?.getAttribute("aria-current")).toBeNull();
});

test("a click picks its row", () => {
  const { onPick } = shown();

  fireEvent.click(screen.getByRole("button", { name: "two · read-only" }));

  expect(onPick).toHaveBeenCalledWith(1);
});

test("each workspace's row has a remove button, which removes it, and Add a path or URL… none", () => {
  const { onRemove, onPick } = shown();

  const removes = screen.getAllByRole("button", { name: "Remove" });
  fireEvent.click(removes[1] as HTMLElement);

  expect(removes).toHaveLength(2);
  expect(onRemove).toHaveBeenCalledWith(1);
  expect(onPick).not.toHaveBeenCalled();
});

test("focus moving to a row highlights it", () => {
  const { onHighlight, onPick } = shown();

  fireEvent.focus(screen.getByRole("button", { name: "one · /src/one" }));

  expect(onHighlight).toHaveBeenCalledWith(0);
  expect(onPick).not.toHaveBeenCalled();
});

test("the hint says esc closes it only once the app is on a workspace", () => {
  shown(true, "No such session");

  expect(screen.getByText("j/k move · enter open · x remove · esc close")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toBe("No such session");
});

test("before a workspace is picked the hint leaves esc out, and no note shows", () => {
  shown();

  expect(screen.getByText("j/k move · enter open · x remove")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("the picker is a quick switcher near the top of the page, the highlighted row tinted", () => {
  shown();

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  expect(dialog.className).toBe("dialog switcher");
  expect(dialog.parentElement?.className).toBe("overlay switching");
  expect(screen.getByRole("button", { name: "two · read-only" }).className).toBe(
    "row nav-item highlighted",
  );
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a workspace's row leads with its avatar, its initials drawn from an attribute", () => {
  shown();

  const avatar = screen.getByRole("button", { name: "one · /src/one" }).firstElementChild;
  expect(avatar?.className).toBe(`avatar nav-avatar hue-${findHue("one")}`);
  expect(avatar?.getAttribute("data-initial")).toBe("ON");
  expect(avatar?.textContent).toBe("");
});

test("a workspace with agents running in it shows a running dot", () => {
  showBusy();

  const [one] = screen.getAllByRole("listitem");
  expect(one?.querySelector("button .status.running")?.getAttribute("aria-label")).toBe(
    "Agents running",
  );
  expect(
    within(screen.getByRole("button", { name: "two · read-only" })).queryByRole("img"),
  ).toBeNull();
  const cloning = screen.getByRole("button", { name: "Cloning y… 42%" });
  expect(cloning.querySelector(".status.running")).not.toBeNull();
  const batch = screen.getByRole("button", { name: "Batch sweep · running · 0/0 done" });
  expect(batch.querySelector("svg")).not.toBeNull();
});
