import { waitFor } from "@testing-library/react";
import { act } from "react";

/** A stand-in for the browser's WebSocket, keeping the URLs opened and the frames sent. */
class StandInWebSocket {
  static urls: string[] = [];
  static sockets: StandInWebSocket[] = [];
  static sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage = null;
  onclose = null;

  constructor(url: string) {
    StandInWebSocket.urls.push(url);
    StandInWebSocket.sockets.push(this);
  }

  send(text: string): void {
    StandInWebSocket.sent.push(text);
  }

  close(): void {}
}

beforeEach(() => {
  StandInWebSocket.urls = [];
  StandInWebSocket.sockets = [];
  StandInWebSocket.sent = [];
  vi.stubGlobal("WebSocket", StandInWebSocket);
});

afterEach(() => {
  document.body.innerHTML = "";
  localStorage.clear();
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

  expect(document.querySelector("#root h1")?.textContent).toBe("Orbit");
  await waitFor(() => expect(StandInWebSocket.urls).toContain(`ws://${window.location.host}/ws`));
  expect(fetch).toHaveBeenCalledWith("/config.json");
});

test("the entry makes command ids without crypto.randomUUID, which plain HTTP lacks", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  serveConfig({ url: "wss://cp/", version: "1.2" });
  const getRandomValues = crypto.getRandomValues.bind(crypto);
  vi.stubGlobal("crypto", { getRandomValues });

  await act(async () => {
    await import("./main");
  });
  await waitFor(() => expect(StandInWebSocket.sockets).not.toEqual([]));
  act(() => {
    for (const socket of StandInWebSocket.sockets) {
      socket.onopen?.();
    }
  });

  expect(document.querySelector("#root h1")?.textContent).toBe("Orbit");
  await waitFor(() => expect(StandInWebSocket.sent).not.toEqual([]));
  const hello = JSON.parse(StandInWebSocket.sent[0] ?? "{}") as { command_id: string };
  expect(hello.command_id).toMatch(
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
  );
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

test("the page waiting for /config.json shows the stored theme", async () => {
  document.body.innerHTML = '<div id="root"></div>';
  delete document.documentElement.dataset.theme;
  localStorage.setItem("orbit.theme", "dark");
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise(() => {})),
  );

  await act(async () => {
    await import("./main");
  });

  expect(document.querySelector("#root p")?.textContent).toBe("Connecting…");
  expect(document.documentElement.dataset.theme).toBe("dark");
});

test("mounting the entry without #root fails saying so", async () => {
  await expect(import("./main")).rejects.toThrow("no #root element");
});
