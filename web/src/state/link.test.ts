/** How the link shows: the banner over the composer, the pill and its modals. */

import type { LinkState } from "../link/state";
import {
  type ChoiceEvent,
  chooseEvent,
  computeLostDelay,
  DISCONNECT,
  describeLink,
  describeLinkPill,
  findLinkNotice,
  KEEP_TRYING,
  type LinkPill,
  LOST_AFTER_MS,
  RECONNECT,
} from "./link";

const URL = "wss://cp/";

test.each<[LinkState | null, string | null]>([
  [{ kind: "connected", url: URL }, null],
  [{ kind: "reconnecting", url: URL, since: 0 }, "Reconnecting to wss://cp/…"],
  [{ kind: "stopped", url: URL }, "Reconnecting to wss://cp/…"],
  [{ kind: "ended", url: URL, reason: "x" }, null],
  [null, null],
])("the link in %j shows the banner %j", (link, status) => {
  expect(describeLink(link)).toBe(status);
});

test.each<[LinkState | null, LinkPill]>([
  [null, { word: "connecting…", tone: "warn" }],
  [
    { kind: "connected", url: URL },
    { word: "connected", tone: "ok" },
  ],
  [
    { kind: "reconnecting", url: URL, since: 0 },
    { word: "reconnecting…", tone: "warn" },
  ],
  [
    { kind: "stopped", url: URL },
    { word: "reconnecting…", tone: "warn" },
  ],
  [
    { kind: "tokenRefused", url: URL, message: "no" },
    { word: "disconnected", tone: "error" },
  ],
  [
    { kind: "handshakeFailed", url: URL, message: "no" },
    { word: "disconnected", tone: "error" },
  ],
  [
    { kind: "ended", url: URL, reason: "x" },
    { word: "disconnected", tone: "error" },
  ],
])("the link in %j shows the pill %j", (link, pill) => {
  expect(describeLinkPill(link)).toEqual(pill);
});

test("the user is asked two minutes after the link went down, at once if that's past", () => {
  expect(computeLostDelay(1000, 1000)).toBe(LOST_AFTER_MS);
  expect(computeLostDelay(1000, 61_000)).toBe(60_000);
  expect(computeLostDelay(0, LOST_AFTER_MS * 2)).toBe(0);
});

test("a link down two minutes asks whether to keep trying or disconnect", () => {
  expect(findLinkNotice({ kind: "reconnecting", url: URL, since: 0 }, "lost")).toEqual({
    title: "Lost the control plane at wss://cp/",
    message: "Orbit has been trying to reconnect to wss://cp/ for two minutes.",
    choices: [KEEP_TRYING, DISCONNECT],
  });
});

test("a stopped control plane asks whether to keep trying, Keep trying first", () => {
  expect(findLinkNotice({ kind: "reconnecting", url: URL, since: 0 }, "stopped")).toEqual({
    title: "The control plane stopped",
    message: "The control plane at wss://cp/ is shutting down. Orbit keeps trying to reconnect.",
    choices: [KEEP_TRYING, DISCONNECT],
  });
});

test("a link that ended offers only to reconnect, giving the reason", () => {
  expect(findLinkNotice({ kind: "ended", url: URL, reason: "x" }, "nothing")).toEqual({
    title: "Disconnected",
    message:
      "The connection to the control plane at wss://cp/ ended: x. Reconnecting would end the same way.",
    choices: [RECONNECT],
  });
  expect(findLinkNotice({ kind: "ended", url: URL, reason: "" }, "nothing")?.message).toBe(
    "The connection to the control plane at wss://cp/ ended. Reconnecting would end the same way.",
  );
});

test("a refused token or handshake shows its reason with advice", () => {
  const token = findLinkNotice(
    { kind: "tokenRefused", url: URL, message: "Token refused …" },
    "nothing",
  );
  const handshake = findLinkNotice(
    { kind: "handshakeFailed", url: URL, message: "TLS …" },
    "nothing",
  );

  expect(token).toEqual({
    title: "Can't connect",
    message: "Token refused … Check the token file orbit web reads.",
    choices: [RECONNECT],
  });
  expect(handshake?.message).toBe("TLS … Check the URL and the TLS options given to orbit web.");
});

test("a link up, retrying unasked, or yet to be reported shows no modal", () => {
  expect(findLinkNotice({ kind: "connected", url: URL }, "nothing")).toBeNull();
  expect(findLinkNotice({ kind: "reconnecting", url: URL, since: 0 }, "nothing")).toBeNull();
  expect(findLinkNotice(null, "lost")).toBeNull();
});

test.each<[string, ChoiceEvent]>([
  [KEEP_TRYING, { kind: "keptTrying" }],
  [DISCONNECT, { kind: "disconnected" }],
  [RECONNECT, { kind: "reconnected" }],
  ["anything else", { kind: "reconnected" }],
])("picking %j in a notice is %j", (choice, event) => {
  expect(chooseEvent(choice)).toEqual(event);
});
