import { useId } from "react";
import { conversationTitle } from "../view/workspaces";

/**
 * The conversation window's frame, titled with the session's `name`, and `read-only` after it
 * while it's viewed `readOnly`; empty for now.
 */
export function Conversation({
  name,
  readOnly = false,
}: {
  readonly name: string;
  readonly readOnly?: boolean;
}) {
  const titleId = useId();
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name, readOnly)}</h2>
    </section>
  );
}
