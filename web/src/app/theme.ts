import type { Media } from "../link/media";
import type { Preferences } from "../link/preferences";
import {
  pickTheme,
  readThemeChoice,
  SYSTEM_DARK_QUERY,
  THEME_KEY,
  type Theme,
} from "../view/theme";

export function findStartingTheme(preferences: Preferences, media: Media): Theme {
  return pickTheme(readThemeChoice(preferences.read(THEME_KEY)), media.matches(SYSTEM_DARK_QUERY));
}
