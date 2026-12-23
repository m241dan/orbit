export interface SocketHandlers {
  opened(): void;
  received(text: string): void;
  /** The socket closed with `code` and `reason`, or never opened. */
  closed(code: number, reason: string): void;
}

export interface Socket {
  send(text: string): void;
  close(): void;
}

export type OpenSocket = (url: string, handlers: SocketHandlers) => Socket;

export const openBrowserSocket: OpenSocket = (url, handlers) => {
  const websocket = new WebSocket(url);
  websocket.onopen = () => handlers.opened();
  websocket.onmessage = (message: MessageEvent<unknown>) => {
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
