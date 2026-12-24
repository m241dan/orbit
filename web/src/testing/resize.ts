import { act } from "@testing-library/react";

export class FakeResizeObserver {
  static last: FakeResizeObserver | null = null;
  readonly callback: ResizeObserverCallback;
  observed = false;

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    FakeResizeObserver.last = this;
  }

  observe(): void {
    this.observed = true;
  }

  disconnect(): void {
    this.observed = false;
  }

  resize(rect: { width: number; height: number } | null): void {
    const entries = rect === null ? [] : [{ contentRect: rect }];
    act(() => this.callback(entries as unknown as ResizeObserverEntry[], this as never));
  }
}
