import { TOGGLE_NAV_KEY } from "../control/nav-keys";
import { OPEN_REPORTS_KEY } from "../control/report-keys";
import type { Clock } from "../link/clock";
import { DISCONNECT, type LinkPill } from "../state/link";
import type { NavMode } from "../state/navRail";
import { wordKeyedTitle } from "../view/keys";
import { COLLAPSE_NAV_LABEL, EXPAND_NAV_LABEL, NAV_LABEL, type NavLists } from "../view/nav";
import { REPORTS_TITLE } from "../view/reports";
import { labelThemeChoice, THEME_LABEL, type ThemeChoice } from "../view/theme";
import { Brand, NAV_ID } from "./Frame";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";
import { type NavListActions, NavListing } from "./NavLists";
import { NavRail } from "./NavRail";

/** What the nav's items do: open the reports, cycle the theme, disconnect, and toggle the rail. */
export interface NavActions {
  readonly onReports: () => void;
  readonly onTheme: () => void;
  readonly onDisconnect: () => void;
  readonly onToggle: () => void;
}

/** What the nav shows, as `Nav` takes it. */
interface NavProps {
  readonly mode: NavMode;
  readonly pill: LinkPill;
  readonly lists: NavLists;
  readonly listActions: NavListActions;
  readonly theme: ThemeChoice;
  readonly reportsEnabled: boolean;
  readonly actions: NavActions;
  readonly clock: Clock;
}

/**
 * The nav on the left in `mode`: in full, the brand beside the connection `pill` and the toggle
 * collapsing it, then the `lists`, doing what `listActions` says, its sessions aged by `clock` as
 * they're drawn, then, at its foot, Reports, enabled while `reportsEnabled`, Theme, saying the
 * `theme` chosen, and Disconnect, each doing what `actions` says; as a rail, the toggle showing it
 * in full again over the rail's icons.
 */
export function Nav(props: NavProps) {
  const { mode, actions } = props;
  return (
    <nav id={NAV_ID} className="nav" aria-label={NAV_LABEL}>
      {mode === "rail" ? (
        <>
          <NavToggle label={EXPAND_NAV_LABEL} onToggle={actions.onToggle} />
          <NavRail
            pill={props.pill}
            theme={props.theme}
            reportsEnabled={props.reportsEnabled}
            lists={props.lists}
            listActions={props.listActions}
            onReports={actions.onReports}
            onTheme={actions.onTheme}
          />
        </>
      ) : (
        <FullNav {...props} />
      )}
    </nav>
  );
}

/** The button at the nav's top saying `label`, collapsing it or showing it in full on `onToggle`. */
function NavToggle({ label, onToggle }: { readonly label: string; readonly onToggle: () => void }) {
  return (
    <button
      type="button"
      className="btn btn-ghost btn-icon nav-toggle"
      aria-label={label}
      title={wordKeyedTitle(label, TOGGLE_NAV_KEY)}
      onClick={onToggle}
    >
      <Icon name="PANEL" />
    </button>
  );
}

/** The nav in full, as `Nav` describes it. */
function FullNav({ pill, theme, reportsEnabled, lists, listActions, actions, clock }: NavProps) {
  return (
    <>
      <div className="nav-brand">
        <Brand />
        <span className={`pill ${pill.tone}`}>
          <span className="dot" />
          {pill.word}
        </span>
        <NavToggle label={COLLAPSE_NAV_LABEL} onToggle={actions.onToggle} />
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
    </>
  );
}
