/** The workspace picker's rows, note and hint. */

import { fireEvent, render, screen, within } from "@testing-library/react";
import type { Workspace } from "../state/app";
import { WorkspacePicker } from "./WorkspacePicker";

const WORKSPACES: Workspace[] = [
  { id: "w1", label: "one", path: "/src/one", readOnly: false, managed: false, sessions: [] },
  { id: "w2", label: "two", path: null, readOnly: true, managed: false, sessions: [] },
];

function shown(onWorkspace = false, note: string | null = null) {
  const onPick = vi.fn();
  render(
    <WorkspacePicker
      workspaces={WORKSPACES}
      agents={[]}
      highlighted={1}
      note={note}
      onWorkspace={onWorkspace}
      onPick={onPick}
    />,
  );
  return onPick;
}

test("each workspace is a row, the highlighted one marked", () => {
  shown();

  const dialog = screen.getByRole("dialog", { name: "Workspaces" });
  const rows = within(dialog).getAllByRole("button");
  expect(rows.map((row) => row.textContent)).toEqual(["one · /src/one", "two · read-only"]);
  expect(rows[1]?.getAttribute("aria-current")).toBe("true");
  expect(rows[0]?.getAttribute("aria-current")).toBeNull();
});

test("a click picks its row", () => {
  const onPick = shown();

  fireEvent.click(screen.getByRole("button", { name: "two · read-only" }));

  expect(onPick).toHaveBeenCalledWith(1);
});

test("the hint says esc closes it only once the app is on a workspace", () => {
  shown(true, "No such session");

  expect(screen.getByText("j/k move · enter open · esc close")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toBe("No such session");
});

test("before a workspace is picked the hint leaves esc out, and no note shows", () => {
  shown();

  expect(screen.getByText("j/k move · enter open")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
