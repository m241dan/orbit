import { render, screen } from "@testing-library/react";
import { listShortcutGroups } from "../view/shortcuts";
import { ShortcutSheet } from "./ShortcutSheet";

function listBodyGroupTitles(): string[] {
  return [
    ...document.querySelectorAll(".shortcuts-body > .shortcut-columns > .shortcut-group"),
  ].map((group) => group.getAttribute("aria-label") ?? "");
}

test("the shortcut sheet puts every group, in order, into the columns inside its scrolling body", () => {
  render(
    <ShortcutSheet
      groups={listShortcutGroups()}
      filter=""
      onFilter={() => {}}
      onClose={() => {}}
    />,
  );

  expect(listBodyGroupTitles()).toEqual(listShortcutGroups().map((group) => group.title));
  expect(screen.getByRole("listitem", { name: "Stop run: ctrl+s" })).toBeTruthy();
});
