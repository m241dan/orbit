/** What Flow's 3D scenes draw alike: task labels' classes, pinned labels, materials, rings and what a scene makes once. */

import { Color, DoubleSide, FrontSide, LineBasicMaterial } from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import {
  drawRing,
  type LabelTone,
  makeLazily,
  makeMaterial,
  makeOnce,
  mapLabels,
  pinLabel,
  pinTaskLabel,
  type TaskLabel,
} from "./parts";

/** The label of the task `id`, in `tone` if given. */
function makeLabel(id: string, tone?: LabelTone): TaskLabel {
  const label = { id, text: `#${id}`, title: `#${id} Task ${id}`, at: [1, 2, 3] } as const;
  return tone === undefined ? label : { ...label, tone };
}

test.each([
  ["plain", "l3"],
  ["error", "l3 err"],
  ["warning", "l3 warn"],
  [undefined, "l3"],
] as const)("a task label in tone %s has the class %s", (tone, className) => {
  const pinned = pinTaskLabel(makeLabel("7", tone));
  expect(pinned.element.className).toBe(className);
});

test("a task label names its task in data-task and reads its text and title", () => {
  const pinned = pinTaskLabel(makeLabel("7", "error"));
  expect(pinned.element.dataset.task).toBe("7");
  expect(pinned.element.textContent).toBe("#7");
  expect(pinned.element.title).toBe("#7 Task 7");
  expect(pinned.position.toArray()).toEqual([1, 2, 3]);
});

test.each([
  ["start", [0, 0.5]],
  ["end", [1, 0.5]],
  ["middle", [0.5, 1]],
] as const)("a task label aligned %s hangs from its point at %j", (align, centre) => {
  const pinned = pinTaskLabel({ ...makeLabel("7"), align });
  expect(pinned.center.toArray()).toEqual(centre);
});

test("a task label with no align is centred on its point", () => {
  expect(pinTaskLabel(makeLabel("7")).center.toArray()).toEqual([0.5, 0.5]);
});

test("a pinned label reads its text, takes its class, and sits where it's pinned", () => {
  const pinned = pinLabel("code", [4, 5, 6], "l3 plain");
  expect(pinned).toBeInstanceOf(CSS2DObject);
  expect(pinned.element.textContent).toBe("code");
  expect(pinned.element.className).toBe("l3 plain");
  expect(pinned.position.toArray()).toEqual([4, 5, 6]);
});

test("a pinned label's title is its text unless given one", () => {
  expect(pinLabel("code", [0, 0, 0], "l3").element.title).toBe("code");
  expect(pinLabel("#7", [0, 0, 0], "l3", "#7 Task 7").element.title).toBe("#7 Task 7");
});

test("a material glows in its colour, opaque and front-sided unless told otherwise", () => {
  const colour = new Color("#123456");
  const material = makeMaterial(colour);
  expect(material.color.equals(colour)).toBe(true);
  expect(material.emissive.equals(colour)).toBe(true);
  expect(material.emissiveIntensity).toBe(0.35);
  expect(material.roughness).toBe(0.5);
  expect(material.metalness).toBe(0.05);
  expect(material.opacity).toBe(1);
  expect(material.transparent).toBe(false);
  expect(material.side).toBe(FrontSide);
});

test("a material takes the glow, opacity and side it's given, see-through below opacity 1", () => {
  const material = makeMaterial(new Color("#123456"), {
    glow: 0.9,
    opacity: 0.08,
    side: DoubleSide,
  });
  expect(material.emissiveIntensity).toBe(0.9);
  expect(material.opacity).toBe(0.08);
  expect(material.transparent).toBe(true);
  expect(material.side).toBe(DoubleSide);
});

test("a ring has its count of points, each placed by its angle, in its material", () => {
  const material = new LineBasicMaterial();
  const ring = drawRing(4, (angle) => [Math.cos(angle), 0, Math.sin(angle)], material);
  const positions = ring.geometry.getAttribute("position");
  expect(ring.material).toBe(material);
  expect(positions.count).toBe(4);
  expect(positions.getX(0)).toBeCloseTo(1);
  expect(positions.getZ(1)).toBeCloseTo(1);
  expect(positions.getX(2)).toBeCloseTo(-1);
  expect(positions.getZ(3)).toBeCloseTo(-1);
});

test("labels map each task's id to the element pinned for it", () => {
  const labels = [makeLabel("7"), makeLabel("9")];
  const pinned = labels.map(pinTaskLabel);
  const mapped = mapLabels(labels, pinned);
  expect([...mapped.keys()]).toEqual(["7", "9"]);
  expect(mapped.get("9")).toBe(pinned[1]?.element);
});

test("made once, each key's value is made on first asking and handed out after", () => {
  const make = vi.fn((key: string) => ({ key }));
  const once = makeOnce(make);
  expect(make).not.toHaveBeenCalled();
  const first = once("a");
  expect(once("a")).toBe(first);
  expect(once("b")).not.toBe(first);
  expect(make).toHaveBeenCalledTimes(2);
});

test("made lazily, a value is made on first asking, once, and handed out after", () => {
  const make = vi.fn(() => ({}));
  const lazily = makeLazily(make);
  expect(make).not.toHaveBeenCalled();
  expect(lazily()).toBe(lazily());
  expect(make).toHaveBeenCalledTimes(1);
});
