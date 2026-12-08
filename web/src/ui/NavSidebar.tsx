import { DISCONNECT, type LinkPill } from "../state/link";
import type { NavLists } from "../view/nav";
import { REPORTS_TITLE } from "../view/reports";
import { labelThemeChoice, type ThemeChoice } from "../view/theme";
import { Brand, NAV_ID } from "./Frame";
import { Icon, type NavListActions, NavListing } from "./NavLists";

/** The label of the nav. */
export const NAV_LABEL = "Workspaces and sessions";

/** What the nav's items do: open the reports, cycle the theme, and disconnect. */
export interface NavActions {
  readonly onReports: () => void;
  readonly onTheme: () => void;
  readonly onDisconnect: () => void;
}

/**
 * The nav on the left: the brand beside the connection `pill`, then the `lists`, doing what
 * `listActions` says, then, at its foot, Reports, enabled
 * while `reportsEnabled`, Theme, saying the `theme` chosen, and Disconnect, each doing what
 * `actions` says.
 */
export function NavSidebar({
  pill,
  theme,
  reportsEnabled,
  lists,
  listActions,
  actions,
}: {
  readonly pill: LinkPill;
  readonly lists: NavLists;
  readonly listActions: NavListActions;
  readonly theme: ThemeChoice;
  readonly reportsEnabled: boolean;
  readonly actions: NavActions;
}) {
  return (
    <nav id={NAV_ID} className="nav" aria-label={NAV_LABEL}>
      <div className="nav-brand">
        <Brand />
        <span className={`pill ${pill.tone}`}>
          <span className="dot" />
          {pill.word}
        </span>
      </div>
      <NavListing lists={lists} actions={listActions} />
      <div className="nav-foot">
        <button
          type="button"
          className="nav-item"
          aria-label={REPORTS_TITLE}
          title="ctrl+k"
          disabled={!reportsEnabled}
          onClick={actions.onReports}
        >
          <Icon path="M7 3h7l5 5v13H7zM14 3v5h5" />
          <span className="label">{REPORTS_TITLE}</span>
          <kbd>ctrl+k</kbd>
        </button>
        <button type="button" className="nav-item" onClick={actions.onTheme}>
          <Icon path="M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z" />
          <span className="label">Theme</span>
          <span className="meta">{labelThemeChoice(theme)}</span>
        </button>
        <button type="button" className="nav-item" onClick={actions.onDisconnect}>
          <Icon path="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4" />
          <span className="label">{DISCONNECT}</span>
        </button>
      </div>
    </nav>
  );
}
