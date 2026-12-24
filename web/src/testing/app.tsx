import { act, fireEvent, render } from "@testing-library/react";
import type { ComponentProps } from "react";
import { App } from "../app/App";
import { startLink } from "../app/connect";
import { type FakeClock, type FakeSocket, fakeDeps } from "./fakes";

export type Socket = () => FakeSocket;

type AppProps = Partial<ComponentProps<typeof App>>;

interface Served {
  readonly socket: Socket;
  readonly clock: FakeClock;
}

interface Opening {
  readonly workspace?: object;
  readonly snapshot?: object;
  readonly props?: AppProps;
}

export const TODAY = { id: "s1", name: "today", active: true };

let seq = 1000;

export function receive(
  socket: Socket,
  payload: object,
  session: string | null = "s1",
  workspace: string | null = session && "w1",
): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace, payload }));
}

export function greetApp(socket: Socket, catalog: object): void {
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], ...catalog }, null);
}

export function serveApp(catalog: object, props: AppProps = {}): Served {
  const { sockets, clock, deps } = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", deps, () => "h1");
  let made = 0;
  const newId = () => {
    made += 1;
    return `c${made}`;
  };
  render(<App startLink={start} clock={clock} newId={newId} {...props} />);
  const socket = () => sockets.last;
  greetApp(socket, catalog);
  return { socket, clock };
}

export function pickFirstSession(): void {
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
}

export function openSession({ workspace, snapshot, props }: Opening = {}): Served {
  const mine = { id: "w1", label: "mine", sessions: [TODAY], ...workspace };
  const served = serveApp({ workspaces: [mine] }, props);
  pickFirstSession();
  receive(served.socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    ...snapshot,
  });
  return served;
}
