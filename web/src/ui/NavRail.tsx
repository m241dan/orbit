import { SEARCH_SESSIONS_KEY, SWITCH_WORKSPACE_KEY } from "../control/app-keys";
import { OPEN_REPORTS_KEY } from "../control/report-keys";
import type { LinkPill } from "../state/link";
import { wordKeyedTitle } from "../view/keys";
import { BATCHES_TITLE, CHOOSE_WORKSPACE, type NavLists, SESSIONS_RAIL_LABEL } from "../view/nav";
import { REPORTS_TITLE } from "../view/reports";
import { NEW_SESSION_LABEL } from "../view/sessions";
import { THEME_LABEL, type ThemeChoice, wordThemeTitle } from "../view/theme";
import { BRAND_NAME } from "../view/topBar";
import { Icon, type IconName } from "./Icon";
import type { NavListActions } from "./NavLists";

/**
 * The nav collapsed to its rail of icons, as the Flow mockups draw it: the logo, the badge of the
 * workspace open, Sessions, Batches and New session, as `lists` allows them, then, at its foot,
 * Reports, enabled while `reportsEnabled`, Theme, saying the `theme` chosen, and the connection
 * `pill`'s dot; each icon titled with its whole label and doing what the full nav's item does
 * through `listActions`, `onReports` and `onTheme`.
 */
export function NavRail({
  pill,
  theme,
  reportsEnabled,
  lists,
  listActions,
  onReports,
  onTheme,
}: {
  readonly pill: LinkPill;
  readonly theme: ThemeChoice;
  readonly reportsEnabled: boolean;
  readonly lists: NavLists;
  readonly listActions: NavListActions;
  readonly onReports: () => void;
  readonly onTheme: () => void;
}) {
  const searchable = lists.sessions?.searchable === true;
  const workspace = lists.current?.label ?? CHOOSE_WORKSPACE;
  return (
    <>
      <h1 className="nav-brand brand rail-brand" title={BRAND_NAME} aria-label={BRAND_NAME}>
        <span className="logo" aria-hidden="true" />
      </h1>
      <div className="rail-items" inert={lists.covered}>
        <button
          type="button"
          className="rail-badge"
          aria-label={workspace}
          title={wordKeyedTitle(workspace, SWITCH_WORKSPACE_KEY)}
          onClick={listActions.onSwitch}
        >
          {lists.current?.initials ?? "+"}
        </button>
        <RailButton
          icon="SESSION"
          label={SESSIONS_RAIL_LABEL}
          title={wordKeyedTitle(SESSIONS_RAIL_LABEL, SEARCH_SESSIONS_KEY)}
          disabled={!searchable}
          onClick={listActions.onSearch}
        />
        <RailButton icon="BATCH" label={BATCHES_TITLE} onClick={listActions.onSwitch} />
        <RailButton
          icon="PLUS"
          label={NEW_SESSION_LABEL}
          disabled={!searchable}
          onClick={listActions.onNewSession}
        />
      </div>
      <div className="rail-foot">
        <RailButton
          icon="DOCUMENT"
          label={REPORTS_TITLE}
          title={wordKeyedTitle(REPORTS_TITLE, OPEN_REPORTS_KEY)}
          disabled={!reportsEnabled}
          onClick={onReports}
        />
        <RailButton
          icon="MOON"
          label={THEME_LABEL}
          title={wordThemeTitle(theme)}
          onClick={onTheme}
        />
        <span
          className={`pill ${pill.tone} rail-pill`}
          role="img"
          aria-label={pill.word}
          title={pill.word}
        >
          <span className="dot" />
        </span>
      </div>
    </>
  );
}

/** A ghost icon button of the rail showing `icon`, labelled `label`, titled `title` or else `label`. */
function RailButton({
  icon,
  label,
  title = label,
  disabled = false,
  onClick,
}: {
  readonly icon: IconName;
  readonly label: string;
  readonly title?: string;
  readonly disabled?: boolean;
  readonly onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="btn btn-ghost btn-icon"
      aria-label={label}
      title={title}
      disabled={disabled}
      onClick={onClick}
    >
      <Icon name={icon} />
    </button>
  );
}
