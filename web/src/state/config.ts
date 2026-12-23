export interface Config {
  readonly url: string;
  readonly version: string;
}

/** Throws if `value` isn't a `Config`. */
export function parseConfig(value: unknown): Config {
  const config = value as Partial<Record<keyof Config, unknown>> | null;
  if (typeof config?.url !== "string" || typeof config.version !== "string") {
    throw new Error("/config.json names no control plane URL and version.");
  }
  return { url: config.url, version: config.version };
}

export function wsUrlFor(location: { readonly protocol: string; readonly host: string }): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws`;
}
