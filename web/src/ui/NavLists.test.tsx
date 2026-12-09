/** The nav's lists laid out: what shows of the sessions before a session is viewed. */

import { render, screen } from "@testing-library/react";
import { SWITCH_WORKSPACE_KEY } from "../control/app-keys";
import { FakeClock } from "../testing/fakes";
import { wordKeyedTitle } from "../view/keys";
import { type NavLists, SEARCH_LABEL, SWITCH_LABEL } from "../view/nav";
import { type NavListActions, NavListing } from "./NavLists";

const IGNORED = () => {};

const CLOCK = new FakeClock();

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
        lastActive: null,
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
  render(<NavListing lists={LISTS} actions={ACTIONS} clock={CLOCK} />);

  expect(screen.getByRole("button", { name: "main" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "New session" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Search sessions" })).toBeNull();
});

test("a workspace without a path shows only its name in the switcher", () => {
  render(<NavListing lists={LISTS} actions={ACTIONS} clock={CLOCK} />);

  expect(screen.getByTitle("Switch workspace (alt+w)").textContent).toBe("MImine");
});

test("the switcher's and the search button's titles end with the keys bound to them", () => {
  const searchable: NavLists = {
    ...LISTS,
    sessions: { rows: [], note: null, searchable: true },
  };
  render(<NavListing lists={searchable} actions={ACTIONS} clock={CLOCK} />);
  expect(screen.getByTitle(wordKeyedTitle(SWITCH_LABEL, SWITCH_WORKSPACE_KEY))).toBeTruthy();
  expect(wordKeyedTitle(SWITCH_LABEL, SWITCH_WORKSPACE_KEY)).toBe("Switch workspace (alt+w)");
  expect(screen.getByLabelText(SEARCH_LABEL).getAttribute("title")).toBe(
    "Search sessions (ctrl+p)",
  );
});
