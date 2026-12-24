import { PROTOCOL_VERSION } from "../protocol";
import { fakeDeps } from "../testing/fakes";
import { startLink } from "./connect";

test("a link started connects to the relay and greets with a versioned Hello first", () => {
  const { sockets, deps } = fakeDeps();

  startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", deps, () => "c1");
  sockets.last.open();

  expect(sockets.last.url).toBe("ws://localhost/ws");
  expect(sockets.last.commands()).toEqual([
    {
      command_id: "c1",
      payload: {
        type: "hello",
        client: "orbit-web 1.2",
        protocol_version: PROTOCOL_VERSION,
        brief_tasks: true,
      },
    },
  ]);
});
