export type ThemeChoice = "system" | "light" | "dark";

export type Theme = "light" | "dark";

export const THEME_KEY = "orbit.theme";

export const THEME_LABEL = "Theme";

export function readThemeChoice(stored: string | null): ThemeChoice {
  return stored === "light" || stored === "dark" ? stored : "system";
}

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

export function pickTheme(choice: ThemeChoice, systemDark: boolean): Theme {
  if (choice !== "system") {
    return choice;
  }
  return systemDark ? "dark" : "light";
}

export function labelThemeChoice(choice: ThemeChoice): string {
  return THEME_LABELS[choice];
}

export function wordThemeTitle(choice: ThemeChoice): string {
  return `${THEME_LABEL}: ${labelThemeChoice(choice)}`;
}

const THEME_LABELS: Readonly<Record<ThemeChoice, string>> = {
  system: "System",
  light: "Light",
  dark: "Dark",
};

export const SYSTEM_DARK_QUERY = "(prefers-color-scheme: dark)";
