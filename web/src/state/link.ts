import type { LinkState } from "../link/state";
import type { ConfirmNotice } from "../view/confirm";
import type { AppEvent, Asking } from "./app";

export const LOST_AFTER_MS = 120_000;

export const KEEP_TRYING = "Keep trying";
export const DISCONNECT = "Disconnect";
export const RECONNECT = "Reconnect";

export type Notice = ConfirmNotice;

export function describeLink(link: LinkState | null): string | null {
  switch (link?.kind) {
    case "reconnecting":
    case "stopped":
      return `Reconnecting to ${link.url}…`;
    default:
      return null;
  }
}

export type PillTone = "ok" | "warn" | "error";

export interface LinkPill {
  readonly word: string;
  readonly tone: PillTone;
}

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

export function computeLostDelay(since: number, now: number): number {
  return Math.max(0, LOST_AFTER_MS - (now - since));
}

function lostNotice(url: string): Notice {
  return {
    title: `Lost the control plane at ${url}`,
    message: `Orbit has been trying to reconnect to ${url} for two minutes.`,
    choices: [KEEP_TRYING, DISCONNECT],
  };
}

function stoppedNotice(url: string): Notice {
  return {
    title: "The control plane stopped",
    message: `The control plane at ${url} is shutting down. Orbit keeps trying to reconnect.`,
    choices: [KEEP_TRYING, DISCONNECT],
  };
}

function endedNotice(url: string, reason: string): Notice {
  const because = reason ? `: ${reason}.` : ".";
  return {
    title: "Disconnected",
    message: `The connection to the control plane at ${url} ended${because} Reconnecting would end the same way.`,
    choices: [RECONNECT],
  };
}

function refusedNotice(message: string, advice: string): Notice {
  return { title: "Can't connect", message: `${message} ${advice}`, choices: [RECONNECT] };
}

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

export function findLinkNotice(link: LinkState | null, asking: Asking): Notice | null {
  if (link === null || asking === "nothing") {
    return finalNotice(link);
  }
  return asking === "lost" ? lostNotice(link.url) : stoppedNotice(link.url);
}

export type ChoiceEvent = Extract<
  AppEvent,
  { kind: "keptTrying" | "disconnected" | "reconnected" }
>;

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
