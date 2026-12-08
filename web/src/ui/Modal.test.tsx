/** The modal's choices, by keyboard and mouse. */

import { fireEvent, render, screen } from "@testing-library/react";
import { Modal } from "./Modal";

const NOTICE = { title: "Lost", message: "Still trying.", choices: ["Keep trying", "Disconnect"] };

function shown() {
  const onChoose = vi.fn();
  render(<Modal notice={NOTICE} onChoose={onChoose} />);
  return onChoose;
}

test("the modal shows its title and message with the first choice focused", () => {
  shown();

  expect(screen.getByRole("alertdialog", { name: "Lost" })).toBeTruthy();
  expect(screen.getByText("Still trying.")).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep trying" }));
});

test("the modal is a dialog whose first choice is its primary one", () => {
  shown();

  expect(screen.getByRole("alertdialog").classList.contains("dialog")).toBe(true);
  expect(screen.getByRole("button", { name: "Keep trying" }).className).toBe("btn btn-primary");
  expect(screen.getByRole("button", { name: "Disconnect" }).className).toBe("btn");
});

test("the choice the notice names primary shows so, while the first stays focused", () => {
  render(<Modal notice={{ ...NOTICE, primary: "Disconnect" }} onChoose={vi.fn()} />);

  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep trying" }));
  expect(screen.getByRole("button", { name: "Keep trying" }).className).toBe("btn");
  expect(screen.getByRole("button", { name: "Disconnect" }).className).toBe("btn btn-primary");
});

test("escape picks the first choice", () => {
  const onChoose = shown();

  fireEvent.keyDown(screen.getByRole("button", { name: "Disconnect" }), { key: "Escape" });

  expect(onChoose).toHaveBeenCalledWith("Keep trying");
});

test("escape picks the choice named for it, while the first stays focused", () => {
  const onChoose = vi.fn();
  const notice = { ...NOTICE, choices: ["Keep", "Delete", "Cancel"] };
  render(<Modal notice={notice} escaping="Cancel" onChoose={onChoose} />);

  fireEvent.keyDown(screen.getByRole("button", { name: "Keep" }), { key: "Escape" });

  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep" }));
  expect(onChoose).toHaveBeenCalledWith("Cancel");
});

test("enter picks the focused choice", () => {
  const onChoose = shown();

  fireEvent.keyDown(screen.getByRole("button", { name: "Disconnect" }), { key: "Enter" });

  expect(onChoose).toHaveBeenCalledWith("Disconnect");
});

test("enter with no choice focused picks the first", () => {
  const onChoose = shown();

  fireEvent.keyDown(screen.getByText("Still trying."), { key: "Enter" });

  expect(onChoose).toHaveBeenCalledWith("Keep trying");
});

test("other keys pick nothing", () => {
  const onChoose = shown();

  fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "a" });

  expect(onChoose).not.toHaveBeenCalled();
});

test("a click picks its choice", () => {
  const onChoose = shown();

  fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));

  expect(onChoose).toHaveBeenCalledWith("Disconnect");
});

test("a modal with no choices picks nothing on escape", () => {
  const onChoose = vi.fn();
  render(<Modal notice={{ ...NOTICE, choices: [] }} onChoose={onChoose} />);

  fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });

  expect(onChoose).toHaveBeenCalledWith("");
});
