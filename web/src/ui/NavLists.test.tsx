/** The nav's lists laid out: what shows of the sessions before a session is viewed. */

import { render, screen } from "@testing-library/react";
import type { NavLists } from "../view/nav";
import { type NavListActions, NavListing } from "./NavLists";

const IGNORED = () => {};

const ACTIONS: NavListActions = {
  onSwitch: IGNORED,
  onNewSession: IGNORED,
  onSearch: IGNORED,
  onSession: IGNORED,
  onRenameSession: IGNORED,
  onDeleteSession: IGNORED,
  onWorkspace: IGNORED,
  onRemoveWorkspace: IGNORED,
  onAdd: IGNORED,
  onBatch: IGNORED,
};

const LISTS: NavLists = {
  current: { label: "mine", path: null, initials: "MI" },
  sessions: {
    rows: [
      {
        id: "s1",
        name: "main",
        active: false,
        viewed: false,
        openable: true,
        renamable: true,
        deletable: true,
      },
    ],
    note: null,
    searchable: false,
  },
  workspaces: [],
  batches: [],
  covered: false,
};

test("sessions that can't be searched yet list without New session or search", () => {
  render(<NavListing lists={LISTS} actions={ACTIONS} />);

  expect(screen.getByRole("button", { name: "main" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "New session" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Search sessions" })).toBeNull();
});

test("a workspace without a path shows only its name in the switcher", () => {
  render(<NavListing lists={LISTS} actions={ACTIONS} />);

  expect(screen.getByTitle("Switch workspace (alt+w)").textContent).toBe("MImine");
});
