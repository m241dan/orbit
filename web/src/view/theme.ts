/** Which theme the page shows: the user's choice, or the system's while the user leaves it. */

/** The theme the user chose: the system's, or light or dark whatever the system says. */
export type ThemeChoice = "system" | "light" | "dark";

/** A theme the page shows. */
export type Theme = "light" | "dark";

/** The key the theme choice is kept under in the browser's storage. */
export const THEME_KEY = "orbit.theme";

/** The label of the nav's button cycling the theme choice. */
export const THEME_LABEL = "Theme";

/** The theme choice `stored`, read from storage: `light` or `dark`, anything else `system`. */
export function readThemeChoice(stored: string | null): ThemeChoice {
  return stored === "light" || stored === "dark" ? stored : "system";
}

/** The choice after `choice` as the Theme button cycles them: system, light, dark, system. */
export function stepThemeChoice(choice: ThemeChoice): ThemeChoice {
  switch (choice) {
    case "system":
      return "light";
    case "light":
      return "dark";
    case "dark":
      return "system";
  }
}

/** The theme the page shows for `choice`, the system's, dark while `systemDark`, for `system`. */
export function pickTheme(choice: ThemeChoice, systemDark: boolean): Theme {
  if (choice !== "system") {
    return choice;
  }
  return systemDark ? "dark" : "light";
}

/** What the Theme button says of `choice`: `System`, `Light` or `Dark`. */
export function labelThemeChoice(choice: ThemeChoice): string {
  return THEME_LABELS[choice];
}

/** The rail's Theme button's title, saying `choice`: `Theme: System`, say. */
export function wordThemeTitle(choice: ThemeChoice): string {
  return `${THEME_LABEL}: ${labelThemeChoice(choice)}`;
}

const THEME_LABELS: Readonly<Record<ThemeChoice, string>> = {
  system: "System",
  light: "Light",
  dark: "Dark",
};

/** The media query matching while the system's theme is dark. */
export const SYSTEM_DARK_QUERY = "(prefers-color-scheme: dark)";
