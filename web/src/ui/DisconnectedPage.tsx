import { RECONNECT } from "../state/link";
import { DISCONNECTED_NOTE } from "../view/banners";

/** The page saying the user disconnected, with the button connecting anew, `onReconnect`. */
export function DisconnectedPage({ onReconnect }: { readonly onReconnect: () => void }) {
  return (
    <section className="disconnected">
      <p>{DISCONNECTED_NOTE}</p>
      <button type="button" onClick={onReconnect}>
        {RECONNECT}
      </button>
    </section>
  );
}
