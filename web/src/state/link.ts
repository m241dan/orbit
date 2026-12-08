import type { LinkState } from "../link/state";
import type { AppEvent, Asking } from "./app";

/** How long the link is down before the user is asked whether to keep trying, in ms. */
export const LOST_AFTER_MS = 120_000;

export const KEEP_TRYING = "Keep trying";
export const DISCONNECT = "Disconnect";
export const RECONNECT = "Reconnect";

/** A modal: its `title`, its `message` and its `choices`, the first picked on escape. */
export interface Notice {
  readonly title: string;
  readonly message: string;
  readonly choices: readonly string[];
}

/** The status line by the prompt for the link in `link`, if it shows one. */
export function describeLink(link: LinkState | null): string | null {
  switch (link?.kind) {
    case "connected":
      return `Connected to ${link.url}`;
    case "reconnecting":
    case "stopped":
      return `Reconnecting to ${link.url}…`;
    default:
      return null;
  }
}

/** How a pill's word reads: well, a warning, or an error. */
export type PillTone = "ok" | "warn" | "error";

/** The connection pill in the nav: its `word`, and the `tone` it's drawn in. */
export interface LinkPill {
  readonly word: string;
  readonly tone: PillTone;
}

/**
 * The connection pill for the link in `link`: `connected`; `connecting…` before the link
 * reports, and `reconnecting…` while it's retried; `disconnected` once it won't be.
 */
export function describeLinkPill(link: LinkState | null): LinkPill {
  switch (link?.kind) {
    case undefined:
      return { word: "connecting…", tone: "warn" };
    case "connected":
      return { word: "connected", tone: "ok" };
    case "reconnecting":
    case "stopped":
      return { word: "reconnecting…", tone: "warn" };
    default:
      return { word: "disconnected", tone: "error" };
  }
}

/** The milliseconds from `now` until the user is asked whether to keep trying a link down `since`. */
export function computeLostDelay(since: number, now: number): number {
  return Math.max(0, LOST_AFTER_MS - (now - since));
}

/** The modal asking whether to keep trying `url`, which hasn't answered for two minutes. */
function lostNotice(url: string): Notice {
  return {
    title: `Lost the control plane at ${url}`,
    message: `Orbit has been trying to reconnect to ${url} for two minutes.`,
    choices: [KEEP_TRYING, DISCONNECT],
  };
}

/** The modal saying the control plane at `url` stopped, offering to keep trying. */
function stoppedNotice(url: string): Notice {
  return {
    title: "The control plane stopped",
    message: `The control plane at ${url} is shutting down. Orbit keeps trying to reconnect.`,
    choices: [KEEP_TRYING, DISCONNECT],
  };
}

/** The modal saying the link to `url` ended for good, for `reason` if one was given. */
function endedNotice(url: string, reason: string): Notice {
  const because = reason ? `: ${reason}.` : ".";
  return {
    title: "Disconnected",
    message: `The connection to the control plane at ${url} ended${because} Reconnecting would end the same way.`,
    choices: [RECONNECT],
  };
}

/** The modal saying the link can't be made, as `message` says, with `advice`. */
function refusedNotice(message: string, advice: string): Notice {
  return { title: "Can't connect", message: `${message} ${advice}`, choices: [RECONNECT] };
}

/** The modal saying why the link in `link`, if it's one not retried, won't be. */
function finalNotice(link: LinkState | null): Notice | null {
  switch (link?.kind) {
    case "tokenRefused":
      return refusedNotice(link.message, "Check the token file orbit web reads.");
    case "handshakeFailed":
      return refusedNotice(link.message, "Check the URL and the TLS options given to orbit web.");
    case "ended":
      return endedNotice(link.url, link.reason);
    default:
      return null;
  }
}

/** The modal to show for the link in `link` while asking `asking`, if any. */
export function findLinkNotice(link: LinkState | null, asking: Asking): Notice | null {
  if (link === null || asking === "nothing") {
    return finalNotice(link);
  }
  return asking === "lost" ? lostNotice(link.url) : stoppedNotice(link.url);
}

/** What the user picking a notice's choice does: keep trying, disconnect, or reconnect. */
export type ChoiceEvent = Extract<
  AppEvent,
  { kind: "keptTrying" | "disconnected" | "reconnected" }
>;

/**
 * What the user picking `choice` in a link's notice does: `Keep trying` keeps trying,
 * `Disconnect` disconnects, and any other choice reconnects.
 */
export function chooseEvent(choice: string): ChoiceEvent {
  switch (choice) {
    case KEEP_TRYING:
      return { kind: "keptTrying" };
    case DISCONNECT:
      return { kind: "disconnected" };
    default:
      return { kind: "reconnected" };
  }
}
