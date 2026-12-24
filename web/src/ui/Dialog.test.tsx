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

test("a dialog framed as a page is its own element, with only its classes, over no overlay", () => {
  render(
    <Dialog frame="page" tag="section" className="page" label="Batch" focusing="self">
      {() => <h2>Somewhere</h2>}
    </Dialog>,
  );

  const dialog = screen.getByRole("dialog", { name: "Batch" });
  expect(dialog.tagName).toBe("SECTION");
  expect(dialog.className).toBe("page");
  expect(dialog.getAttribute("aria-modal")).toBe("true");
  expect(dialog.parentElement?.className).not.toContain("overlay");
  expect(document.activeElement).toBe(dialog);
});

test("a dialog framed as a page is a div named by its title unless given a tag", () => {
  render(
    <Dialog frame="page" className="reports-list">
      {(titleId) => <h2 id={titleId}>Reports</h2>}
    </Dialog>,
  );

  const dialog = screen.getByRole("dialog", { name: "Reports" });
  expect(dialog.tagName).toBe("DIV");
  expect(dialog.className).toBe("reports-list");
  expect(dialog.parentElement?.className).toBe("");
});
