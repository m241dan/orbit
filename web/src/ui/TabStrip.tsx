import type { Tab } from "../view/tabs";

/**
 * The strip of the conversation's `tabs` above its timeline, the one keyed `active` selected, a
 * tab clicked going to `onTab`.
 */
export function TabStrip({
  tabs,
  active,
  onTab,
}: {
  readonly tabs: readonly Tab[];
  readonly active: string | null;
  readonly onTab: (key: string | null) => void;
}) {
  return (
    <div className="tab-strip" role="tablist" aria-label="Tabs">
      {tabs.map((tab) => (
        <button
          key={tab.key ?? ""}
          type="button"
          role="tab"
          aria-selected={tab.key === active}
          className="strip-tab"
          onClick={() => onTab(tab.key)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}
