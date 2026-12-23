import type { Timer } from "./clock";

export interface Frames {
  next(call: (time: number) => void): Timer;
}

export const browserFrames: Frames = {
  next: (call) => {
    const id = requestAnimationFrame(call);
    return { cancel: () => cancelAnimationFrame(id) };
  },
};
