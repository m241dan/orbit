import { act } from "react";

afterEach(() => {
  document.body.innerHTML = "";
  vi.resetModules();
});

test("mounting the entry renders the app on #root", async () => {
  document.body.innerHTML = '<div id="root"></div>';

  await act(async () => {
    await import("./main");
  });

  expect(document.querySelector("#root h1")?.textContent).toBe("orbit");
});

test("mounting the entry without #root fails saying so", async () => {
  await expect(import("./main")).rejects.toThrow("no #root element");
});
