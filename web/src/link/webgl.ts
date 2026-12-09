/** Whether the browser can draw in WebGL, which Flow's 3D needs. */

/** Whether the browser can draw in 3D: WebGL `available`, or `missing`. */
export type WebGLSupport = "available" | "missing";

/**
 * Whether a canvas `makeCanvas` makes gives a WebGL context: `available` when it does, `missing`
 * when it gives none or throws, as a browser with WebGL turned off, or jsdom, does.
 */
export function checkWebGL(
  makeCanvas: () => HTMLCanvasElement = () => document.createElement("canvas"),
): WebGLSupport {
  try {
    const canvas = makeCanvas();
    const context = canvas.getContext("webgl2") ?? canvas.getContext("webgl");
    return context === null ? "missing" : "available";
  } catch {
    return "missing";
  }
}
