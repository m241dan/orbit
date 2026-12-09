/** The key badge's markup. */

import { render } from "@testing-library/react";
import { Kbd } from "./Kbd";

test("a key badge is hidden from assistive technology by default", () => {
  const { container } = render(<Kbd name="ctrl+r" />);
  const kbd = container.querySelector("kbd");

  expect(kbd?.textContent).toBe("ctrl+r");
  expect(kbd?.getAttribute("aria-hidden")).toBe("true");
});

test("a key badge read in running text is left to assistive technology", () => {
  const { container } = render(<Kbd name="?" reading="read" />);
  const kbd = container.querySelector("kbd");

  expect(kbd?.textContent).toBe("?");
  expect(kbd?.hasAttribute("aria-hidden")).toBe(false);
});
