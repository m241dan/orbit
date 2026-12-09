import { useEffect, useId, useRef } from "react";
import {
  type ApprovalDecision,
  askHeldCard,
  type HeldRequest,
  listHeldChoices,
  nameHeld,
  wordMoreHeld,
} from "../view/approvals";
import { wordKeyedTitle } from "../view/keys";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";

/**
 * The request held for approval that a card asks about, how many wait after it, `waiting`,
 * deciding it, `onDecide`, and measuring its card as it arrives, `onPlace`, which returns what
 * stops measuring.
 */
export interface Decision {
  readonly request: HeldRequest;
  readonly waiting: number;
  readonly onDecide: (request: HeldRequest, decision: ApprovalDecision) => void;
  readonly onPlace: (request: HeldRequest, card: Element) => () => void;
}

/**
 * The card at the end of the timeline asking about the request `decision` holds: its title behind
 * a shield in the warning colour, its
 * question, a call's arguments in a block, and a button for each of its choices, by its label and
 * its key's badge, deciding it as the key does; `+N more` while others wait. It's measured as each
 * request it asks about arrives.
 */
export function DecisionCard({ decision }: { readonly decision: Decision }) {
  const { request, waiting, onDecide, onPlace } = decision;
  const titleId = useId();
  const card = useRef<HTMLElement>(null);
  useEffect(() => onPlace(request, card.current as HTMLElement), [request, onPlace]);
  const { question, input } = askHeldCard(request);
  const more = wordMoreHeld(waiting);
  return (
    <li>
      <section className="decision" aria-labelledby={titleId} ref={card}>
        <h3 id={titleId}>
          <Icon name="SHIELD" />
          {nameHeld(request)}
        </h3>
        <p>{question}</p>
        {input === null ? null : <pre>{input}</pre>}
        <div className="actions">
          {listHeldChoices(request).map(({ key, decision: choice, label }, index) => (
            <button
              key={key}
              type="button"
              className={index === 0 ? "btn btn-primary" : "btn"}
              title={wordKeyedTitle(label, key)}
              onClick={() => onDecide(request, choice)}
            >
              {label} <Kbd name={key} />
            </button>
          ))}
          {more === "" ? null : <span className="more">{more}</span>}
        </div>
      </section>
    </li>
  );
}
