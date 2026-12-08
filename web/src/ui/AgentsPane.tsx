import { memo, useId } from "react";
import { AGENTS_TITLE, type AgentRow, describeAgent, NO_AGENTS_LABEL } from "../view/agents";

/** What the user does to the agents pane, each told to its listener. */
export interface AgentsActions {
  /** The pane clicked outside its rows, which selects it. */
  readonly onSelect: () => void;
  /** A row clicked, by its agent's id, which highlights it. */
  readonly onRow: (id: string) => void;
  /** A row's cancel button clicked, by its agent's id, which cancels that agent's work. */
  readonly onCancel: (id: string) => void;
}

/**
 * The agents pane: a row for each of `rows`, its line and a button cancelling its agent's work,
 * or the row saying none run, then `subtitle`, whether review is paused, if any, where the TUI's
 * pane has its border's subtitle; the row `highlighted` marked while it's `active`, outlined while
 * it's `selected`, more so while it's `active`. What the user does goes to `actions`.
 */
export const AgentsPane = memo(function AgentsPane({
  rows,
  subtitle,
  highlighted,
  selected,
  active,
  actions,
}: {
  readonly rows: readonly AgentRow[];
  readonly subtitle: string;
  readonly highlighted: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: AgentsActions;
}) {
  const titleId = useId();
  const marked = active ? highlighted : null;
  const clicked = (event: { readonly target: EventTarget }) => {
    const target = event.target as Element;
    const row = target.closest("[data-agent]");
    if (row === null) {
      actions.onSelect();
    } else if (target.closest(".agent-cancel") === null) {
      actions.onRow(row.getAttribute("data-agent") as string);
    }
  };
  const outline = active ? " active" : selected ? " selected" : "";
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the pane's keys are bound on the page.
    <section className={`agents${outline}`} aria-labelledby={titleId} onClick={clicked}>
      <h2 id={titleId}>{AGENTS_TITLE}</h2>
      <ul className="agent-rows">
        {rows.length === 0 ? <li className="agent-row empty">{NO_AGENTS_LABEL}</li> : null}
        {rows.map((row) => (
          <AgentRowView
            key={row.agentId}
            row={row}
            highlighted={row.agentId === marked}
            onCancel={actions.onCancel}
          />
        ))}
      </ul>
      {subtitle === "" ? null : <p className="pane-subtitle">{subtitle}</p>}
    </section>
  );
});

/** An agent's `row`, marked while `highlighted`, its button cancelling its work through `onCancel`. */
function AgentRowView({
  row,
  highlighted,
  onCancel,
}: {
  readonly row: AgentRow;
  readonly highlighted: boolean;
  readonly onCancel: (id: string) => void;
}) {
  return (
    <li
      className={`agent-row${highlighted ? " highlighted" : ""}`}
      data-agent={row.agentId}
      aria-current={highlighted ? "true" : undefined}
    >
      <span className="agent-line">{describeAgent(row)}</span>
      <button
        type="button"
        tabIndex={-1}
        className="agent-cancel"
        aria-label={`Cancel ${row.agentId}`}
        title="c"
        onClick={() => onCancel(row.agentId)}
      >
        ✕
      </button>
    </li>
  );
}
