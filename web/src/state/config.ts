/** What the relay's `/config.json` says: the control plane's URL and orbit's version. */
export interface Config {
  readonly url: string;
  readonly version: string;
}

/** `value`, the relay's `/config.json`, as a `Config`; throws if it isn't one. */
export function parseConfig(value: unknown): Config {
  const config = value as Partial<Record<keyof Config, unknown>> | null;
  if (typeof config?.url !== "string" || typeof config.version !== "string") {
    throw new Error("/config.json names no control plane URL and version.");
  }
  return { url: config.url, version: config.version };
}

/** The relay's WebSocket for the page at `location`: `ws(s)://<page host>/ws`. */
export function wsUrlFor(location: { readonly protocol: string; readonly host: string }): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws`;
}
