/** The theme the page shows as it loads, before the app renders and takes the theme over. */

import type { Media } from "../link/media";
import type { Preferences } from "../link/preferences";
import {
  pickTheme,
  readThemeChoice,
  SYSTEM_DARK_QUERY,
  THEME_KEY,
  type Theme,
} from "../view/theme";

/** The theme for the choice kept in `preferences`, the system's, as `media` says now, for `system`. */
export function findStartingTheme(preferences: Preferences, media: Media): Theme {
  return pickTheme(readThemeChoice(preferences.read(THEME_KEY)), media.matches(SYSTEM_DARK_QUERY));
}
