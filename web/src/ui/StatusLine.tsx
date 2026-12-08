import type { LinkState } from "../link/state";
import { describeLink } from "../state/link";

/** The status line by the prompt, saying how the link in `link` stands, if it says anything. */
export function StatusLine({ link }: { readonly link: LinkState | null }) {
  const text = describeLink(link);
  return (
    <footer className="prompt-area">
      {text === null ? null : (
        <p className="status-text" role="status">
          {text}
        </p>
      )}
    </footer>
  );
}
