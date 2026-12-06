/** The socket over the browser's WebSocket. */

import { openBrowserSocket } from "./socket";

/** A stand-in for the browser's WebSocket, recording what's done with it. */
class StandInWebSocket {
  static last: StandInWebSocket | null = null;
  readonly sent: string[] = [];
  closed = false;
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: unknown }) => void) | null = null;
  onclose: ((close: { code: number; reason: string }) => void) | null = null;

  constructor(readonly url: string) {
    StandInWebSocket.last = this;
  }

  send(text: string): void {
    this.sent.push(text);
  }

  close(): void {
    this.closed = true;
  }
}

function openStandIn() {
  const handlers = { opened: vi.fn(), received: vi.fn(), closed: vi.fn() };
  const socket = openBrowserSocket("ws://localhost/ws", handlers);
  const websocket = StandInWebSocket.last;
  if (websocket === null) {
    throw new Error("No WebSocket was made.");
  }
  return { handlers, socket, websocket };
}

beforeEach(() => {
  vi.stubGlobal("WebSocket", StandInWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("the socket opens a WebSocket to the URL and passes on what becomes of it", () => {
  const { handlers, websocket } = openStandIn();

  websocket.onopen?.();
  websocket.onmessage?.({ data: "frame" });
  websocket.onclose?.({ code: 1001, reason: "bye" });

  expect(websocket.url).toBe("ws://localhost/ws");
  expect(handlers.opened).toHaveBeenCalledOnce();
  expect(handlers.received).toHaveBeenCalledWith("frame");
  expect(handlers.closed).toHaveBeenCalledWith(1001, "bye");
});

test("a binary frame isn't passed on", () => {
  const { handlers, websocket } = openStandIn();

  websocket.onmessage?.({ data: new ArrayBuffer(2) });

  expect(handlers.received).not.toHaveBeenCalled();
});

test("the socket sends on and closes its WebSocket", () => {
  const { socket, websocket } = openStandIn();

  socket.send("hello");
  socket.close();

  expect(websocket.sent).toEqual(["hello"]);
  expect(websocket.closed).toBe(true);
});
