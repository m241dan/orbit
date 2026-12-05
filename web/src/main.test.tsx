import { waitFor } from "@testing-library/react";
import { act } from "react";

/** A stand-in for the browser's WebSocket, keeping the URLs opened. */
class StandInWebSocket {
  static urls: string[] = [];
  onopen = null;
  onmessage = null;
  onclose = null;

  constructor(url: string) {
    StandInWebSocket.urls.push(url);
  }

  send(): void {}

  close(): void {}
}

beforeEach(() => {
  StandInWebSocket.urls = [];
  vi.stubGlobal("WebSocket", StandInWebSocket);
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  vi.resetModules();
});

/** Serve `config` as `/config.json`. */
function serveConfig(config: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ json: async () => config })),
  );
}

test("mounting the entry renders the app on #root and links to the relay's /ws", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  serveConfig({ url: "wss://cp/", version: "1.2" });

  await act(async () => {
    await import("./main");
  });

  expect(document.querySelector("#root h1")?.textContent).toBe("orbit");
  await waitFor(() => expect(StandInWebSocket.urls).toContain(`ws://${window.location.host}/ws`));
  expect(fetch).toHaveBeenCalledWith("/config.json");
});

test("a /config.json that can't be read is shown", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  serveConfig({ url: "wss://cp/" });

  await act(async () => {
    await import("./main");
  });

  await waitFor(() =>
    expect(document.querySelector("#root p")?.textContent).toBe(
      "Can't read /config.json: /config.json names no control plane URL and version.",
    ),
  );
  expect(StandInWebSocket.urls).toEqual([]);
});

test("mounting the entry without #root fails saying so", async () => {
  await expect(import("./main")).rejects.toThrow("no #root element");
});
