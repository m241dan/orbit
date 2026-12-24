import { fireEvent, render, screen } from "@testing-library/react";
import { TextDialog } from "./TextDialog";

test("an alert text dialog shows its title, text and hint and takes the focus, its first button primary", () => {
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
  expect(dialog.className).toBe("dialog why halt");
  expect(dialog.querySelector(".dialog-body.why-text")?.textContent).toBe("The disk is full.");
  expect(dialog.querySelector(".hint")?.textContent).toBe("enter try again · esc close");
  expect(document.activeElement).toBe(dialog);
  expect(screen.getByRole("button", { name: "Try again" }).className).toBe("btn btn-primary");
  expect(screen.getByRole("button", { name: "Close" }).className).toBe("btn");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(onRetry).toHaveBeenCalledOnce();
  expect(onClose).toHaveBeenCalledOnce();
});

test("a plain text dialog leaves the focus, its scroller going to the pane as it opens and null once it's gone", () => {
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

  expect(document.activeElement).toBe(document.body);
  expect(onPane).toHaveBeenCalledOnce();
  expect(onPane.mock.calls[0]?.[0]).not.toBeNull();
  unmount();
  expect(onPane).toHaveBeenLastCalledWith(null);
});
