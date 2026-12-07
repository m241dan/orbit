/** The toasts the app shows, each until it's dismissed, by a click or once its time is up. */

import type { Toast } from "../view/batches";

/** A toast shown, told apart from the others by its `id`. */
export interface ShownToast extends Toast {
  readonly id: number;
}

/** The toasts `shown`, oldest first, and how many have been `made`, so each gets a new id. */
export interface Toasts {
  readonly shown: readonly ShownToast[];
  readonly made: number;
}

/** No toast shown, none made. */
export const NO_TOASTS: Toasts = { shown: [], made: 0 };

/** `toasts` showing `toast` too, after the others. */
export function addToast(toasts: Toasts, toast: Toast): Toasts {
  const id = toasts.made + 1;
  return { shown: [...toasts.shown, { ...toast, id }], made: id };
}

/** `toasts` without the toast `id`. */
export function dismissToast(toasts: Toasts, id: number): Toasts {
  return { ...toasts, shown: toasts.shown.filter((toast) => toast.id !== id) };
}
