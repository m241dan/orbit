import { memo, useId } from "react";
import { CANCEL_AGENT_KEY } from "../control/agent-keys";
import { AGENTS_TITLE, type AgentRow, describeAgentWork, NO_AGENTS_LABEL } from "../view/agents";
import { findRoleInitial, pickRoleHue } from "../view/roles";
import { costText } from "../view/usage";
import { wordKeyedTitle } from "./Kbd";
import { Icon } from "./NavLists";

/** What a row's cancel button does, as `c` does. */
const CANCEL_LABEL = "Cancel";

/** The cross on a row's cancel button. */
const CROSS_PATH = "M6 6l12 12M18 6L6 18";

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
 * The agents card: a row for each of `rows`, with its role's avatar, what its agent is doing, its
 * cost and a button cancelling its work, or the row saying none run, headed by `subtitle`, whether
 * review is paused, if any, where the TUI's pane has its border's subtitle; the row `highlighted` marked while it's `active`, outlined while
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
    <section className={`card agents${outline}`} aria-labelledby={titleId} onClick={clicked}>
      <div className="card-head">
        <h2 id={titleId}>{AGENTS_TITLE}</h2>
        {subtitle === "" ? null : <span className="sub pane-subtitle">{subtitle}</span>}
      </div>
      <ul className="card-body agent-rows">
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
    </section>
  );
});

/**
 * An agent's `row`: its role's avatar, its id over what it's doing, its cost, and its button
 * cancelling its work through `onCancel`; marked while `highlighted`.
 */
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
      className="agent-row"
      data-agent={row.agentId}
      aria-current={highlighted ? "true" : undefined}
    >
      <span
        className="avatar"
        style={{ background: `var(--role-${pickRoleHue(row.role)})` }}
        aria-hidden="true"
      >
        {findRoleInitial(row.role)}
      </span>
      <span className="agent-who">
        <span className="agent-id">{row.agentId}</span>{" "}
        <span className="what">{describeAgentWork(row)}</span>
      </span>
      <span className="cost">{costText(row.spent)}</span>
      <button
        type="button"
        tabIndex={-1}
        className="btn btn-ghost btn-icon btn-sm agent-cancel"
        aria-label={`Cancel ${row.agentId}`}
        title={wordKeyedTitle(CANCEL_LABEL, CANCEL_AGENT_KEY)}
        onClick={() => onCancel(row.agentId)}
      >
        <Icon path={CROSS_PATH} />
      </button>
    </li>
  );
}
