import { type LinkDeps, LinkSession } from "../link/session";
import { type CommandEnvelope, PROTOCOL_VERSION } from "../protocol";
import type { Config } from "../state/config";

export type Link = Pick<LinkSession, "watch" | "listen" | "send" | "close">;

function helloFor(version: string, commandId: string): CommandEnvelope {
  return {
    command_id: commandId,
    payload: {
      type: "hello",
      client: `orbit-web ${version}`,
      protocol_version: PROTOCOL_VERSION,
      brief_tasks: true,
    },
  };
}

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
