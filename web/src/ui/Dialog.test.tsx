import { render, screen } from "@testing-library/react";
import { createRef } from "react";
import { Dialog } from "./Dialog";

test("a dialog is a modal dialog named by the title it hands its id to", () => {
  render(<Dialog>{(titleId) => <h2 id={titleId}>Spending</h2>}</Dialog>);

  const dialog = screen.getByRole("dialog", { name: "Spending" });
  expect(dialog.getAttribute("aria-modal")).toBe("true");
  expect(dialog.className).toBe("dialog");
  expect(dialog.parentElement?.className).toBe("overlay");
});

test("an alert dialog takes its role, its classes and the overlay's extra classes", () => {
  render(
    <Dialog role="alertdialog" className="why halt" overlay="switching">
      {(titleId) => <h2 id={titleId}>Halted</h2>}
    </Dialog>,
  );

  const dialog = screen.getByRole("alertdialog", { name: "Halted" });
  expect(dialog.className).toBe("dialog why halt");
  expect(dialog.parentElement?.className).toBe("overlay switching");
});

test("a dialog given a label is named by it rather than by a title", () => {
  render(<Dialog label="Explorer">{() => <h2>Somewhere</h2>}</Dialog>);

  const dialog = screen.getByRole("dialog", { name: "Explorer" });
  expect(dialog.getAttribute("aria-labelledby")).toBeNull();
});

test("a dialog that focuses itself takes the focus as it opens", () => {
  const ref = createRef<HTMLDivElement>();
  render(
    <Dialog focusing="self" ref={ref}>
      {(titleId) => <h2 id={titleId}>Halted</h2>}
    </Dialog>,
  );

  const dialog = screen.getByRole("dialog", { name: "Halted" });
  expect(document.activeElement).toBe(dialog);
  expect(dialog.tabIndex).toBe(-1);
  expect(ref.current).toBe(dialog);
});

test("a dialog that doesn't focus itself leaves the focus and isn't focusable", () => {
  render(<Dialog>{(titleId) => <h2 id={titleId}>Spending</h2>}</Dialog>);

  const dialog = screen.getByRole("dialog", { name: "Spending" });
  expect(document.activeElement).toBe(document.body);
  expect(dialog.hasAttribute("tabindex")).toBe(false);
});
