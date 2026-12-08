import { Fragment } from "react";
import { describeTab, isGroupStart, type Tab } from "../view/tabs";

/**
 * The strip of the conversation's `tabs` above its timeline, as pills: the one keyed `active`
 * selected, a pulsing dot before a tab's name while its role is at work, an amber dot after it
 * while it has output not yet seen, a separator between the roles', the triggers' and the
 * temporary tabs, temporary tabs in italics, the All tab counting the requests `held` for
 * approval while there are any, a badge the card at the end of the timeline speaks for; a tab
 * clicked going to `onTab`.
 */
export function TabStrip({
  tabs,
  active,
  held = 0,
  onTab,
}: {
  readonly tabs: readonly Tab[];
  readonly active: string | null;
  readonly held?: number;
  readonly onTab: (key: string | null) => void;
}) {
  return (
    <div className="tabs" role="tablist" aria-label="Tabs">
      {tabs.map((tab, index) => (
        <Fragment key={tab.key ?? ""}>
          {isGroupStart(tabs, index) ? <span className="tab-sep" aria-hidden="true" /> : null}
          <TabPill
            tab={tab}
            selected={tab.key === active}
            held={tab.key === null ? held : 0}
            onTab={onTab}
          />
        </Fragment>
      ))}
    </div>
  );
}

/**
 * The pill of `tab`, `selected` or not, with its dots and the count of the requests `held` for
 * approval it carries, if any; a click going to `onTab`.
 */
function TabPill({
  tab,
  selected,
  held,
  onTab,
}: {
  readonly tab: Tab;
  readonly selected: boolean;
  readonly held: number;
  readonly onTab: (key: string | null) => void;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={selected}
      className={tab.group === "temporary" ? "tab temporary" : "tab"}
      title={describeTab(tab) ?? undefined}
      onClick={() => onTab(tab.key)}
    >
      {tab.activity === "running" ? <span className="live" aria-hidden="true" /> : null}
      {tab.name}
      {tab.seen === "unread" ? <span className="unread" aria-hidden="true" /> : null}
      {held === 0 ? null : (
        <span className="count" aria-hidden="true">
          {held}
        </span>
      )}
    </button>
  );
}
