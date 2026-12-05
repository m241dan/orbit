import { useId } from "react";
import { conversationTitle } from "../view/workspaces";

/** The conversation window's frame, titled with the session's `name`; empty for now. */
export function Conversation({ name }: { readonly name: string }) {
  const titleId = useId();
  return (
    <section className="conversation" aria-labelledby={titleId}>
      <h2 id={titleId}>{conversationTitle(name)}</h2>
    </section>
  );
}
