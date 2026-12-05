/** The conversation window's frame. */

import { render, screen } from "@testing-library/react";
import { Conversation } from "./Conversation";

test("the conversation window is titled with the session's name", () => {
  render(<Conversation name="today" />);

  expect(screen.getByRole("region", { name: "Conversation — today" })).toBeTruthy();
});
