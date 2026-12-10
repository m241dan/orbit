/** How the nav on the left shows: in full, or collapsed to a rail of icons, kept between visits. */

/** How the nav shows: `full`, its lists and labels, or `rail`, a narrow column of icons. */
export type NavMode = "full" | "rail";

/** The key the user's choice of nav, full or rail, is kept under in the browser's storage. */
export const NAV_RAIL_KEY = "orbit.navRail";

/** The nav's mode as the app starts, with the choice `stored` under `NAV_RAIL_KEY`: `rail`, else `full`. */
export function readNavMode(stored: string | null): NavMode {
  return stored === "rail" ? "rail" : "full";
}

/** The mode `alt+b`, or the nav's toggle, switches the nav to from `mode`. */
export function switchNavMode(mode: NavMode): NavMode {
  return mode === "full" ? "rail" : "full";
}
