export type WebGLSupport = "available" | "missing";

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
