/** The browser's animation frames, which the 3D scene turns and flies its camera on. */

import type { Timer } from "./clock";

/** Calls back before the next frame is painted. */
export interface Frames {
  /**
   * Call `call` with the frame's time, in milliseconds, before the next paint, unless the timer
   * returned is cancelled first.
   */
  next(call: (time: number) => void): Timer;
}

/** The browser's `requestAnimationFrame`. */
export const browserFrames: Frames = {
  next: (call) => {
    const id = requestAnimationFrame(call);
    return { cancel: () => cancelAnimationFrame(id) };
  },
};
