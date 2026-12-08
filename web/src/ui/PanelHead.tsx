import { findActionKey } from "../control/run-keys";
import { PANEL_VIEWS, type PanelView } from "../view/panels";
import { Kbd, wordKeyedTitle } from "./Kbd";
import { Icon } from "./NavLists";

const PLAY_PATH = "M7 5l12 7-12 7z";

/**
 * The right panel's header: the switch between the Tasks and Run views, `view` pressed, a pick
 * told to `onView`; what the session has `spent`, if anything; and the accent Run button, called
 * `Run tasks`, enabled while `runOffered`, a click told to `onRun`.
 */
export function PanelHead({
  view,
  onView,
  spent,
  runOffered,
  onRun,
}: {
  readonly view: PanelView;
  readonly onView: (view: PanelView) => void;
  readonly spent: string;
  readonly runOffered: boolean;
  readonly onRun: () => void;
}) {
  const run = findActionKey("run");
  return (
    <div className="panel-head">
      <div className="segmented">
        {PANEL_VIEWS.map((each) => (
          <button
            key={each.view}
            type="button"
            aria-pressed={each.view === view}
            onClick={() => onView(each.view)}
          >
            {each.label}
          </button>
        ))}
      </div>
      <span className="panel-spend">{spent}</span>
      <button
        type="button"
        className="btn btn-accent btn-sm"
        aria-label={run.description}
        title={wordKeyedTitle(run.description, run.key)}
        disabled={!runOffered}
        onClick={onRun}
      >
        <Icon path={PLAY_PATH} />
        {run.label}
        <Kbd name={run.key} />
      </button>
    </div>
  );
}
