/** Starting a link, greeted with the app's Hello. */

import { PROTOCOL_VERSION } from "../protocol";
import { fakeDeps } from "../testing/fakes";
import { helloFor, startLink } from "./connect";

test("the Hello names the web app's version and the protocol's", () => {
  expect(helloFor("1.2", "c1")).toEqual({
    command_id: "c1",
    payload: { type: "hello", client: "orbit-web 1.2", protocol_version: PROTOCOL_VERSION },
  });
});

test("a link started connects to the relay and greets with the Hello first", () => {
  const { sockets, deps } = fakeDeps();

  startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", deps, () => "c1");
  sockets.last.open();

  expect(sockets.last.url).toBe("ws://localhost/ws");
  expect(sockets.last.commands()).toEqual([helloFor("1.2", "c1")]);
});
