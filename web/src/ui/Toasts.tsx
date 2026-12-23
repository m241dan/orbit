import { useEffect } from "react";
import type { Clock } from "../link/clock";
import type { ShownToast } from "../state/toasts";
import { TOAST_LOOKS, TOAST_TIMEOUT_MS, TOASTS_LABEL } from "../view/batches";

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
