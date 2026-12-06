import type { ActionKey } from "../control/run-keys";
import type { RunAction } from "../state/running";

/** The label of the toolbar above the sidebar. */
export const TOOLBAR_LABEL = "Actions";

/**
 * The toolbar above the sidebar: a button for each of `actions`, in order, its key in its tooltip,
 * enabled while `offered` holds its action; a click tells `onAct`.
 */
export function Toolbar({
  actions,
  offered,
  onAct,
}: {
  readonly actions: readonly ActionKey[];
  readonly offered: ReadonlySet<RunAction>;
  readonly onAct: (action: RunAction) => void;
}) {
  return (
    <div className="toolbar" role="toolbar" aria-label={TOOLBAR_LABEL}>
      {actions.map(({ action, key, label }) => (
        <button
          key={action}
          type="button"
          className="tool"
          title={key}
          disabled={!offered.has(action)}
          onClick={() => onAct(action)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
