import { type LinkDeps, LinkSession } from "../link/session";
import { type CommandEnvelope, PROTOCOL_VERSION } from "../protocol";
import type { Config } from "../state/config";

/** What the app uses of a link to the control plane. */
export type Link = Pick<LinkSession, "watch" | "listen" | "send" | "close">;

/** The `Hello` the app opens the stream with, as orbit `version`'s web app, with `commandId`. */
export function helloFor(version: string, commandId: string): CommandEnvelope {
  return {
    command_id: commandId,
    payload: { type: "hello", client: `orbit-web ${version}`, protocol_version: PROTOCOL_VERSION },
  };
}

/**
 * A new link to the control plane `config` names, through the relay's WebSocket at `wsUrl`,
 * reached as `deps` says, greeting it with a `Hello` whose id `newId` makes.
 */
export function startLink(
  config: Config,
  wsUrl: string,
  deps: LinkDeps,
  newId: () => string,
): Link {
  const link = new LinkSession(wsUrl, config.url, deps);
  link.send(helloFor(config.version, newId()));
  return link;
}
