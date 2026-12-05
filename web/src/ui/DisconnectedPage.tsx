import { RECONNECT } from "../state/link";

/** The page saying the user disconnected, with the button connecting anew, `onReconnect`. */
export function DisconnectedPage({ onReconnect }: { readonly onReconnect: () => void }) {
  return (
    <section className="disconnected">
      <p>Disconnected from the control plane.</p>
      <button type="button" onClick={onReconnect}>
        {RECONNECT}
      </button>
    </section>
  );
}
