/** The line icon's markup. */

import { render } from "@testing-library/react";
import { ICON_PATHS, Icon } from "./Icon";

test("an icon is a hidden 24 by 24 line drawn along its named path", () => {
  const { container } = render(<Icon name="PLUS" />);
  const svg = container.querySelector("svg");

  expect(svg?.getAttribute("class")).toBe("ico");
  expect(svg?.getAttribute("viewBox")).toBe("0 0 24 24");
  expect(svg?.getAttribute("aria-hidden")).toBe("true");
  expect(svg?.querySelector("path")?.getAttribute("d")).toBe(ICON_PATHS.PLUS);
});
