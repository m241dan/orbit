import { OPEN_REPORTS_KEY } from "../control/report-keys";
import type { Clock } from "../link/clock";
import { DISCONNECT, type LinkPill } from "../state/link";
import { NAV_LABEL, type NavLists } from "../view/nav";
import { REPORTS_TITLE } from "../view/reports";
import { labelThemeChoice, THEME_LABEL, type ThemeChoice } from "../view/theme";
import { Brand, NAV_ID } from "./Frame";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { type NavListActions, NavListing } from "./NavLists";

/** What the nav's items do: open the reports, cycle the theme, and disconnect. */
export interface NavActions {
  readonly onReports: () => void;
  readonly onTheme: () => void;
  readonly onDisconnect: () => void;
}

/**
 * The nav on the left: the brand beside the connection `pill`, then the `lists`, doing what
 * `listActions` says, its sessions aged by `clock` as they're drawn, then, at its foot, Reports, enabled
 * while `reportsEnabled`, Theme, saying the `theme` chosen, and Disconnect, each doing what
 * `actions` says.
 */
export function Nav({
  pill,
  theme,
  reportsEnabled,
  lists,
  listActions,
  actions,
  clock,
}: {
  readonly pill: LinkPill;
  readonly lists: NavLists;
  readonly listActions: NavListActions;
  readonly theme: ThemeChoice;
  readonly reportsEnabled: boolean;
  readonly actions: NavActions;
  readonly clock: Clock;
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
      <NavListing lists={lists} actions={listActions} clock={clock} />
      <div className="nav-foot">
        <button
          type="button"
          className="nav-item"
          aria-label={REPORTS_TITLE}
          title={OPEN_REPORTS_KEY}
          disabled={!reportsEnabled}
          onClick={actions.onReports}
        >
          <Icon name="DOCUMENT" />
          <span className="label">{REPORTS_TITLE}</span>
          <Kbd name={OPEN_REPORTS_KEY} />
        </button>
        <button type="button" className="nav-item" onClick={actions.onTheme}>
          <Icon name="MOON" />
          <span className="label">{THEME_LABEL}</span>
          <span className="meta">{labelThemeChoice(theme)}</span>
        </button>
        <button type="button" className="nav-item" onClick={actions.onDisconnect}>
          <Icon name="PLUG" />
          <span className="label">{DISCONNECT}</span>
        </button>
      </div>
    </nav>
  );
}
