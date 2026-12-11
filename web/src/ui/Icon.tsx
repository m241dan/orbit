/** The web UI's line icons: one component, and the path of each icon by name. */

/** The path of each line icon, by name, in a 24 by 24 box. */
export const ICON_PATHS = {
  PLUS: "M12 5v14M5 12h14",
  CROSS: "M6 6l12 12M18 6L6 18",
  CARET: "M9 6l6 6-6 6",
  CHEVRON_DOWN: "M6 9l6 6 6-6",
  SEARCH: "M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14zM20 20l-4-4",
  MENU: "M4 6h16M4 12h16M4 18h16",
  STOP: "M6 6h12v12H6z",
  PANEL: "M3 5h18v14H3zM15 5v14",
  PLAY: "M7 5l12 7-12 7z",
  SEND: "M12 19V5M6 11l6-6 6 6",
  ATTACH: "M21 11l-9 9a6 6 0 0 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.9-2.9l8.5-8.4",
  SESSION: "M4 5h16v11H9l-5 4z",
  BATCH: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
  DOCUMENT: "M7 3h7l5 5v13H7zM14 3v5h5",
  MOON: "M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z",
  PLUG: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  LINK: "M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3M18 3v4h-4M6 21v-4h4",
  WARNING: "M12 3l10 18H2zM12 10v5M12 18v.01",
  EYE: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  PAUSE: "M9 5v14M15 5v14",
  BOLT: "M13 3L5 14h6l-1 7 8-11h-6z",
  SHIELD: "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z",
  FLOW: "M5 10a2 2 0 1 0 0 4a2 2 0 0 0 0-4zM19 4a2 2 0 1 0 0 4a2 2 0 0 0 0-4zM19 16a2 2 0 1 0 0 4a2 2 0 0 0 0-4zM7 12h4l6-6M11 12l6 6",
} as const;

/** The name of a line icon. */
export type IconName = keyof typeof ICON_PATHS;

/** The line icon `name` names, hidden from assistive technology. */
export function Icon({ name }: { readonly name: IconName }) {
  return (
    <svg className="ico" viewBox="0 0 24 24" aria-hidden="true">
      <path d={ICON_PATHS[name]} />
    </svg>
  );
}
