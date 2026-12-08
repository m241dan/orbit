import { useEffect } from "react";
import type { Clock } from "../link/clock";
import type { ShownToast } from "../state/toasts";
import { TOAST_LOOKS, TOAST_TIMEOUT_MS } from "../view/batches";

/** The label of the region holding the toasts. */
const TOASTS_LABEL = "Notifications";

/**
 * The toasts `shown`, oldest first, in the page's corner, each going once it's clicked or its
 * time, timed by `clock`, is up, as `onDismiss` hears with its id.
 */
export function Toasts({
  shown,
  clock,
  onDismiss,
}: {
  readonly shown: readonly ShownToast[];
  readonly clock: Clock;
  readonly onDismiss: (id: number) => void;
}) {
  if (shown.length === 0) {
    return null;
  }
  return (
    <section className="toasts" aria-label={TOASTS_LABEL} aria-live="polite">
      {shown.map((toast) => (
        <ToastItem key={toast.id} toast={toast} clock={clock} onDismiss={onDismiss} />
      ))}
    </section>
  );
}

/**
 * `toast`, with the status icon of its severity, going once it's clicked or `TOAST_TIMEOUT_MS`
 * have passed on `clock`.
 */
function ToastItem({
  toast,
  clock,
  onDismiss,
}: {
  readonly toast: ShownToast;
  readonly clock: Clock;
  readonly onDismiss: (id: number) => void;
}) {
  const { id } = toast;
  useEffect(() => {
    const timer = clock.after(TOAST_TIMEOUT_MS, () => onDismiss(id));
    return () => timer.cancel();
  }, [id, clock, onDismiss]);
  return (
    <button type="button" className={`toast ${toast.severity}`} onClick={() => onDismiss(id)}>
      <span className={`status ${TOAST_LOOKS[toast.severity]}`} aria-hidden="true" />
      {toast.message}
    </button>
  );
}
