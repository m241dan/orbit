/** Reading the relay's config, and the WebSocket URL for the page. */

import { parseConfig, wsUrlFor } from "./config";

test("the relay's config gives the control plane URL and version", () => {
  expect(parseConfig({ url: "wss://cp/", version: "1.2" })).toEqual({
    url: "wss://cp/",
    version: "1.2",
  });
});

test.each([null, "text", { url: "wss://cp/" }, { url: 1, version: "1" }])(
  "the config %j is refused",
  (value) => {
    expect(() => parseConfig(value)).toThrow("names no control plane URL and version");
  },
);

test("a page over HTTP links over ws, and one over HTTPS over wss, to its own host", () => {
  expect(wsUrlFor({ protocol: "http:", host: "localhost:8433" })).toBe("ws://localhost:8433/ws");
  expect(wsUrlFor({ protocol: "https:", host: "orbit.lan" })).toBe("wss://orbit.lan/ws");
});
