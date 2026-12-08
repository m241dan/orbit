import { StrictMode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { App } from "./app/App";
import { startLink } from "./app/connect";
import { findStartingTheme } from "./app/theme";
import { browserClock } from "./link/clock";
import { randomId } from "./link/ids";
import { browserMedia } from "./link/media";
import { browserPreferences } from "./link/preferences";
import type { LinkDeps } from "./link/session";
import { openBrowserSocket } from "./link/socket";
import { parseConfig, wsUrlFor } from "./state/config";
import { LonePage } from "./ui/Frame";

/** Read the relay's `/config.json`, then show the app on `root`, linked to its control plane. */
async function boot(root: Root): Promise<void> {
  try {
    const response = await fetch("/config.json");
    const config = parseConfig(await response.json());
    const deps: LinkDeps = {
      openSocket: openBrowserSocket,
      clock: browserClock,
      random: Math.random,
    };
    const wsUrl = wsUrlFor(window.location);
    const start = () => startLink(config, wsUrl, deps, randomId);
    root.render(
      <StrictMode>
        <App startLink={start} clock={browserClock} newId={randomId} />
      </StrictMode>,
    );
  } catch (error) {
    root.render(
      <LonePage>
        <p className="status-text">Can't read /config.json: {(error as Error).message}</p>
      </LonePage>,
    );
  }
}

const element = document.getElementById("root");
if (element === null) {
  throw new Error("The page has no #root element to mount the app on.");
}
document.documentElement.dataset.theme = findStartingTheme(browserPreferences, browserMedia);
const root = createRoot(element);
root.render(
  <LonePage>
    <p className="status-text">Connecting…</p>
  </LonePage>,
);
void boot(root);
