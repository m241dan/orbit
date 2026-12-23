import type { Toast } from "../view/batches";

export interface ShownToast extends Toast {
  readonly id: number;
}

export interface Toasts {
  readonly shown: readonly ShownToast[];
  readonly made: number;
}

export const NO_TOASTS: Toasts = { shown: [], made: 0 };

export function addToast(toasts: Toasts, toast: Toast): Toasts {
  const id = toasts.made + 1;
  return { shown: [...toasts.shown, { ...toast, id }], made: id };
}

export function dismissToast(toasts: Toasts, id: number): Toasts {
  return { ...toasts, shown: toasts.shown.filter((toast) => toast.id !== id) };
}
