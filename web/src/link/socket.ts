/** What a socket tells of itself as it opens, receives and closes. */
export interface SocketHandlers {
  /** The socket opened. */
  opened(): void;
  /** The socket received the text frame `text`. */
  received(text: string): void;
  /** The socket closed with `code` and `reason`, or never opened. */
  closed(code: number, reason: string): void;
}

/** An open, or opening, WebSocket. */
export interface Socket {
  /** Send `text` as a text frame. */
  send(text: string): void;
  /** Close the socket. */
  close(): void;
}

/** Opens a socket to `url`, telling `handlers` what becomes of it. */
export type OpenSocket = (url: string, handlers: SocketHandlers) => Socket;

/** A socket over the browser's `WebSocket`. */
export const openBrowserSocket: OpenSocket = (url, handlers) => {
  const websocket = new WebSocket(url);
  websocket.onopen = () => handlers.opened();
  websocket.onmessage = (message: MessageEvent<unknown>) => {
    // The protocol is text frames alone; a binary one is no event.
    if (typeof message.data === "string") {
      handlers.received(message.data);
    }
  };
  websocket.onclose = (close: CloseEvent) => handlers.closed(close.code, close.reason);
  return {
    send: (text) => websocket.send(text),
    close: () => websocket.close(),
  };
};
