import { render, screen } from "@testing-library/react";
import { App } from "./App";

test("the app shows its name and that it is connecting", () => {
  render(<App />);

  expect(screen.getByRole("heading", { name: "orbit" })).toBeTruthy();
  expect(screen.getByText("Connecting…")).toBeTruthy();
});
