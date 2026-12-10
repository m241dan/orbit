/**
 * What Flow's 3D scenes draw alike: vectors at layout points, labels pinned in the scene, task
 * labels in their tones, materials, rings, the map of each item's label element, and what a scene
 * makes once and shares.
 */

import {
  type Color,
  FrontSide,
  type LineBasicMaterial,
  LineLoop,
  MeshStandardMaterial,
  type Side,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { Point3 } from "../../../view/flow/space3d";

/** The tone of a task's label. */
export type LabelTone = "plain" | "error" | "warning";

/** Which side a label hangs from its point: its left `start`, its right `end`, its foot `middle`. */
export type LabelAlign = "start" | "end" | "middle";

/**
 * The label of the task `id`, reading `text`, its tooltip `title`, pinned `at`, in its `tone`,
 * hung from the side `align` names, centred on its point without one.
 */
export interface TaskLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone?: LabelTone;
  readonly align?: LabelAlign;
}

/** How a material glows, `glow`, how see-through it is, `opacity`, and which `side` it draws. */
export interface MaterialLook {
  readonly glow?: number;
  readonly opacity?: number;
  readonly side?: Side;
}

/** The class of a label's element by its tone. */
const TONE_CLASSES: Readonly<Record<LabelTone, string>> = {
  plain: "",
  error: " err",
  warning: " warn",
};

/** The point of a label, as fractions of its width and height, each side hangs it from. */
const ALIGN_CENTRES: Readonly<Record<LabelAlign, readonly [number, number]>> = {
  start: [0, 0.5],
  end: [1, 0.5],
  middle: [0.5, 1],
};

/** The vector at `point`. */
export function placeVector(point: Point3): Vector3 {
  return new Vector3(...point);
}

/** A label reading `text`, its tooltip `title`, of `className`, pinned at `at`. */
export function pinLabel(text: string, at: Point3, className: string, title = text): CSS2DObject {
  const element = document.createElement("div");
  element.className = className;
  element.textContent = text;
  element.title = title;
  const pinned = new CSS2DObject(element);
  pinned.position.set(...at);
  return pinned;
}

/** The label of a task, `#7 token bucket`, in its tone, hung from its side, named for its item. */
export function pinTaskLabel(label: TaskLabel): CSS2DObject {
  const tone = TONE_CLASSES[label.tone ?? "plain"];
  const pinned = pinLabel(label.text, label.at, `l3${tone}`, label.title);
  pinned.element.dataset.task = label.id;
  if (label.align !== undefined) {
    pinned.center.set(...ALIGN_CENTRES[label.align]);
  }
  return pinned;
}

/** A material of `colour`, glowing, see-through and drawing the side its `look` says. */
export function makeMaterial(
  colour: Color,
  { glow = 0.35, opacity = 1, side = FrontSide }: MaterialLook = {},
): MeshStandardMaterial {
  return new MeshStandardMaterial({
    color: colour,
    emissive: colour,
    emissiveIntensity: glow,
    roughness: 0.5,
    metalness: 0.05,
    transparent: opacity !== 1,
    opacity,
    side,
  });
}

/**
 * A ring of `count` points in `material`, each placed by `place` from its angle round the ring,
 * in radians.
 */
export function drawRing(
  count: number,
  place: (angle: number) => Point3,
  material: LineBasicMaterial,
): LineLoop {
  const points = Array.from({ length: count }, (_, step) =>
    placeVector(place((step / count) * 2 * Math.PI)),
  );
  const ring = new LineLoop(undefined, material);
  ring.geometry.setFromPoints(points);
  return ring;
}

/** Each of `labels`' ids to the element of the label pinned for it, at the same place in `pinned`. */
export function mapLabels(
  labels: readonly TaskLabel[],
  pinned: readonly CSS2DObject[],
): ReadonlyMap<string, HTMLElement> {
  return new Map(pinned.map((label, at) => [labels[at]?.id as string, label.element]));
}

/** `make`, making what it makes of each key once, on first asking, and handing that out after. */
export function makeOnce<K, V>(make: (key: K) => V): (key: K) => V {
  const made = new Map<K, V>();
  return (key) => {
    const found = made.get(key);
    if (found !== undefined) {
      return found;
    }
    const value = make(key);
    made.set(key, value);
    return value;
  };
}

/** `make`, making its value once, on first asking, and handing that out after. */
export function makeLazily<V>(make: () => V): () => V {
  const once = makeOnce<null, V>(make);
  return () => once(null);
}
