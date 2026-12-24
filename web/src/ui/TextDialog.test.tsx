import { fireEvent, render, screen } from "@testing-library/react";
import { TextDialog } from "./TextDialog";

test("a text dialog shows its title, text and hint, with its first button primary", () => {
  const onClose = vi.fn();
  render(
    <TextDialog
      title="Why task 9 failed"
      text="The checks failed."
      hint="esc close"
      buttons={[{ label: "Close", onClick: onClose }]}
      className="why"
      onPane={vi.fn()}
    />,
  );

  const dialog = screen.getByRole("dialog", { name: "Why task 9 failed" });
  expect(dialog.className).toBe("dialog why");
  expect(dialog.querySelector(".dialog-body.why-text")?.textContent).toBe("The checks failed.");
  expect(dialog.querySelector(".hint")?.textContent).toBe("esc close");
  expect(document.activeElement).toBe(document.body);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(onClose).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "Close" }).className).toBe("btn btn-primary");
});

test("an alert text dialog takes the focus, its later buttons plain", () => {
  const onRetry = vi.fn();
  const onClose = vi.fn();
  render(
    <TextDialog
      title="Storage halted"
      text="The disk is full."
      hint="enter try again · esc close"
      buttons={[
        { label: "Try again", onClick: onRetry },
        { label: "Close", onClick: onClose },
      ]}
      className="why halt"
      role="alertdialog"
      onPane={vi.fn()}
    />,
  );

  const dialog = screen.getByRole("alertdialog", { name: "Storage halted" });
  expect(document.activeElement).toBe(dialog);
  expect(screen.getByRole("button", { name: "Try again" }).className).toBe("btn btn-primary");
  expect(screen.getByRole("button", { name: "Close" }).className).toBe("btn");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(onRetry).toHaveBeenCalledOnce();
  expect(onClose).toHaveBeenCalledOnce();
});

test("the text's scroller goes to the pane as it opens, and null once it's gone", () => {
  const onPane = vi.fn();
  const { unmount } = render(
    <TextDialog
      title="Spending"
      text="Nothing spent."
      hint="esc close"
      buttons={[{ label: "Close", onClick: vi.fn() }]}
      className="why"
      onPane={onPane}
    />,
  );

  expect(onPane).toHaveBeenCalledOnce();
  expect(onPane.mock.calls[0]?.[0]).not.toBeNull();
  unmount();
  expect(onPane).toHaveBeenLastCalledWith(null);
});
