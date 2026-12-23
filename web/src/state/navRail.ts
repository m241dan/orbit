export type NavMode = "full" | "rail";

export const NAV_RAIL_KEY = "orbit.navRail";

export function readNavMode(stored: string | null): NavMode {
  return stored === "rail" ? "rail" : "full";
}

export function switchNavMode(mode: NavMode): NavMode {
  return mode === "full" ? "rail" : "full";
}
