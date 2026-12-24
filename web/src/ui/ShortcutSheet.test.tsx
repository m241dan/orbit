import { fireEvent, render, screen } from "@testing-library/react";
import { filterShortcutGroups, listShortcutGroups } from "../view/shortcuts";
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
});

test("the shortcut sheet shows only the groups its filter keeps", () => {
  render(
    <ShortcutSheet
      groups={filterShortcutGroups(listShortcutGroups(), "ctrl+s")}
      filter="ctrl+s"
      onFilter={() => {}}
      onClose={() => {}}
    />,
  );

  expect(listBodyGroupTitles()).toEqual(["Running", "Dialogs"]);
  expect(screen.getAllByRole("listitem").map((item) => item.getAttribute("aria-label"))).toEqual([
    "Stop run: ctrl+s",
    "Save the task: ctrl+s",
  ]);
});

test("typing in the shortcut sheet's filter hands the text on", () => {
  const typed: string[] = [];
  render(
    <ShortcutSheet
      groups={listShortcutGroups()}
      filter=""
      onFilter={(text) => typed.push(text)}
      onClose={() => {}}
    />,
  );

  fireEvent.change(screen.getByRole("textbox", { name: "Filter…" }), {
    target: { value: "stop" },
  });

  expect(typed).toEqual(["stop"]);
});
