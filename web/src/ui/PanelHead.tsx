import { type KeyboardEvent, useRef } from "react";
import { findActionKey } from "../control/run-keys";
import { wordKeyedTitle } from "../view/keys";
import {
  findViewCount,
  PANEL_LABEL,
  PANEL_VIEWS,
  type PanelView,
  stepPanelView,
} from "../view/panels";
import type { TaskTab } from "../view/taskTabs";
import { Icon } from "./Icon";

/** How far each arrow key moves along the panel header's tabs. */
const TAB_STEPS: Readonly<Record<string, 1 | -1>> = { ArrowRight: 1, ArrowLeft: -1 };

/**
 * The right panel's header: the tabs Work, Reviews and Checks, the first two with how many tasks
 * each shows, of `counts`, `view` selected, a pick, by a click or the tablist's arrow keys, told
 * to `onView`; what the session has `spent`, if anything, cut with an ellipsis where the tabs and
 * Run leave it no room, its title saying it whole; and the accent Run button, called `Run tasks`,
 * its key in its tooltip only so the spend has room, a click told to `onRun` while `runOffered`
 * and doing nothing otherwise, when it's `aria-disabled` yet looks enabled, as its key does
 * nothing then.
 */
export function PanelHead({
  view,
  counts,
  onView,
  spent,
  runOffered,
  onRun,
}: {
  readonly view: PanelView;
  readonly counts: Readonly<Record<TaskTab, number>>;
  readonly onView: (view: PanelView) => void;
  readonly spent: string;
  readonly runOffered: boolean;
  readonly onRun: () => void;
}) {
  const run = findActionKey("run");
  return (
    <div className="panel-head">
      <PanelTabs view={view} counts={counts} onView={onView} />
      <span className="panel-spend" title={spent}>
        {spent}
      </span>
      <button
        type="button"
        className="btn btn-accent btn-sm"
        aria-label={run.description}
        title={wordKeyedTitle(run.description, run.key)}
        aria-disabled={runOffered ? undefined : true}
        onClick={runOffered ? onRun : undefined}
      >
        <Icon name="PLAY" />
        {run.label}
      </button>
    </div>
  );
}

/**
 * The panel header's tablist, `view` selected and alone in the tab order, Work and Reviews with
 * their `counts`; a click on a tab, or an arrow key moving along them, which focuses the tab it
 * reaches, told to `onView`. The arrow keys stay in the tablist, so the page's keys don't hear
 * them.
 */
function PanelTabs({
  view,
  counts,
  onView,
}: {
  readonly view: PanelView;
  readonly counts: Readonly<Record<TaskTab, number>>;
  readonly onView: (view: PanelView) => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  const pressed = (event: KeyboardEvent) => {
    const by = TAB_STEPS[event.key];
    if (by === undefined) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    const next = stepPanelView(view, by);
    onView(next);
    const tab = (list.current as HTMLDivElement).querySelector(`[data-view="${next}"]`);
    (tab as HTMLElement).focus();
  };
  return (
    <div
      className="segmented"
      role="tablist"
      aria-label={PANEL_LABEL}
      ref={list}
      onKeyDown={pressed}
    >
      {PANEL_VIEWS.map((each) => (
        <button
          key={each.view}
          type="button"
          role="tab"
          data-view={each.view}
          aria-selected={each.view === view}
          tabIndex={each.view === view ? 0 : -1}
          onClick={() => onView(each.view)}
        >
          {each.label}
          <TabCount count={findViewCount(each.view, counts)} />
        </button>
      ))}
    </div>
  );
}

/** A tab's `count` after its label, if it shows one. */
function TabCount({ count }: { readonly count: number | null }) {
  if (count === null) {
    return null;
  }
  return (
    <>
      {" "}
      <span className="count">{count}</span>
    </>
  );
}
