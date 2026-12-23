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

export type LabelTone = "plain" | "error" | "warning";

export type LabelAlign = "start" | "end" | "middle";

export interface TaskLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone?: LabelTone;
  readonly align?: LabelAlign;
}

export interface MaterialLook {
  readonly glow?: number;
  readonly opacity?: number;
  readonly side?: Side;
}

const TONE_CLASSES: Readonly<Record<LabelTone, string>> = {
  plain: "",
  error: " err",
  warning: " warn",
};

const ALIGN_CENTRES: Readonly<Record<LabelAlign, readonly [number, number]>> = {
  start: [0, 0.5],
  end: [1, 0.5],
  middle: [0.5, 1],
};

export function placeVector(point: Point3): Vector3 {
  return new Vector3(...point);
}

export function pinLabel(text: string, at: Point3, className: string, title = text): CSS2DObject {
  const element = document.createElement("div");
  element.className = className;
  element.textContent = text;
  element.title = title;
  const pinned = new CSS2DObject(element);
  pinned.position.set(...at);
  return pinned;
}

export function pinTaskLabel(label: TaskLabel): CSS2DObject {
  const tone = TONE_CLASSES[label.tone ?? "plain"];
  const pinned = pinLabel(label.text, label.at, `l3${tone}`, label.title);
  pinned.element.dataset.task = label.id;
  if (label.align !== undefined) {
    pinned.center.set(...ALIGN_CENTRES[label.align]);
  }
  return pinned;
}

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

/** `place` takes the angle round the ring in radians. */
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

/** `pinned` holds each label's element at the same index as `labels` holds the label. */
export function mapLabels(
  labels: readonly TaskLabel[],
  pinned: readonly CSS2DObject[],
): ReadonlyMap<string, HTMLElement> {
  return new Map(pinned.map((label, at) => [labels[at]?.id as string, label.element]));
}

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

export function makeLazily<V>(make: () => V): () => V {
  const once = makeOnce<null, V>(make);
  return () => once(null);
}
