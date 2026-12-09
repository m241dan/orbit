/**
 * Flow's 3D stage, the adapter over Three.js: a canvas filling its host with an HTML label layer
 * over it, a camera orbiting under the pointer and zooming on the wheel, turning slowly until
 * first touched, double-clicks picking items, and the camera flying to the item marked. Loaded
 * with the rest of Three.js, on first use.
 */

import {
  Color,
  DataTexture,
  DirectionalLight,
  HemisphereLight,
  type Object3D,
  PerspectiveCamera,
  Raycaster,
  Scene,
  type Texture,
  Vector2,
  Vector3,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CSS2DRenderer } from "three/addons/renderers/CSS2DRenderer.js";
import type { Timer } from "../../../link/clock";
import { DEFAULT_SIZE, type Size } from "../areaSize";
import type { Motion, Scene3d, SceneRenderer, Stage, StageHooks, StageWiring } from "./wiring";

/** The colour of a CSS variable, by its name. */
export type Palette = (token: string) => Color;

/**
 * What a scene's builder makes: its `root`, the objects a double-click `picks`, each naming its
 * item in `userData.item`, the objects that pulse while the scene may move, `pulses`, where each
 * item sits, `anchors`, each item's label element, `labels`, the scene's `centre`, and how far it
 * reaches from it, `reach`.
 */
export interface SceneContent {
  readonly root: Object3D;
  readonly picks: readonly Object3D[];
  readonly pulses: readonly Object3D[];
  readonly anchors: ReadonlyMap<string, Vector3>;
  readonly labels: ReadonlyMap<string, HTMLElement>;
  readonly centre: Vector3;
  readonly reach: number;
}

/**
 * What a stage makes once and lends each scene it builds, freeing it only as the stage goes: the
 * texture glows are drawn with, `glow`.
 */
export interface StageAssets {
  readonly glow: Texture;
}

/** Builds the content of a scene in the colours of a palette, with the stage's assets. */
export type SceneBuilder = (scene: Scene3d, palette: Palette, assets: StageAssets) => SceneContent;

/** How long the camera takes to fly to an item, in milliseconds. */
export const FLY_MS = 600;

/** How fast the scene turns until first touched, as Three.js's controls count it. */
const TURN_SPEED = 0.35;

/** How long a pulse takes, in milliseconds, and how far past its size a pulsing object swells. */
const PULSE_MS = 1400;
const PULSE_SWELL = 0.4;

/** The colour a variable that reads as nothing takes. */
const FALLBACK_COLOUR = "#888888";

/** The class marking a label's item selected. */
const SELECTED = "sel";

/** Where the camera starts, from the scene's centre, in parts of its reach. */
const CAMERA_START = new Vector3(-0.45, 0.55, 1.05);

/** How many pixels the glow's texture has a side. */
const GLOW_PIXELS = 32;

/** A white dot fading out from its centre, the texture glows are drawn with. */
export function makeGlowTexture(): DataTexture {
  const half = GLOW_PIXELS / 2;
  const alpha = (at: number) => {
    const x = (at % GLOW_PIXELS) - half + 0.5;
    const y = Math.floor(at / GLOW_PIXELS) - half + 0.5;
    return Math.round(255 * Math.max(0, 1 - Math.hypot(x, y) / half) ** 2);
  };
  const pixels = Uint8Array.from({ length: GLOW_PIXELS * GLOW_PIXELS * 4 }, (_, at) =>
    at % 4 === 3 ? alpha(Math.floor(at / 4)) : 255,
  );
  const texture = new DataTexture(pixels, GLOW_PIXELS, GLOW_PIXELS);
  texture.needsUpdate = true;
  return texture;
}

/** Three.js's WebGL renderer, drawing with antialiasing on a transparent canvas. */
export function makeWebGLRenderer(): SceneRenderer {
  return new WebGLRenderer({ antialias: true, alpha: true });
}

/** The palette reading each colour through `readToken`, a variable reading as nothing grey. */
export function readPalette(readToken: (name: string) => string): Palette {
  return (token) => new Color(readToken(token) || FALLBACK_COLOUR);
}

/** A flight of the camera's target from `from` to `to`, the camera kept at `offset`. */
interface Flight {
  readonly from: Vector3;
  readonly to: Vector3;
  readonly offset: Vector3;
  start: number | null;
}

/** Whether `touched`, the scene turns under `motion`. */
function isTurning(motion: Motion, touched: boolean): boolean {
  return motion === "full" && !touched;
}

/** How large a pulsing object is at `time`: its size, swelling and shrinking once a pulse. */
export function computePulseScale(time: number): number {
  return 1 + (PULSE_SWELL * (1 - Math.cos((2 * Math.PI * time) / PULSE_MS))) / 2;
}

/** The share of a flight done at `share` of its time, easing in and out. */
function computeFlightShare(share: number): number {
  return share < 0.5 ? 2 * share * share : 1 - (-2 * share + 2) ** 2 / 2;
}

/** Something Three.js made that holds memory until it's disposed. */
interface Disposable {
  dispose(): void;
}

/** The parts of an object under a scene that hold memory or sit in the page. */
type Held = Partial<{
  geometry: Disposable;
  material: (Disposable & { map?: Disposable | null }) | Disposable[];
  element: HTMLElement;
}>;

/** The geometries, materials and textures `held` names, each once. */
function listHeld({ geometry, material }: Held): Disposable[] {
  const materials = [material ?? []].flat() as (Disposable & { map?: Disposable | null })[];
  return [geometry ?? [], ...materials.flatMap((one) => [one.map ?? [], one])].flat();
}

/**
 * Free the geometries, materials and textures under `root`, each once however many objects share
 * it, but those in `kept`, and take its labels off the page.
 */
function freeTree(root: Object3D, kept: ReadonlySet<Disposable>): void {
  const found = new Set<Disposable>();
  root.traverse((each) => {
    for (const one of listHeld(each as Held)) {
      found.add(one);
    }
    (each as Held).element?.remove();
  });
  for (const one of found) {
    if (!kept.has(one)) {
      one.dispose();
    }
  }
}

/**
 * A stage in `host`, built with `wiring`, telling `hooks` of picks and WebGL lost, moving as
 * `motion` allows, its scenes built by `build`.
 */
export class ThreeStage implements Stage {
  readonly #wiring: StageWiring;
  readonly #hooks: StageHooks;
  readonly #build: SceneBuilder;
  readonly #renderer: SceneRenderer;
  readonly #labels = new CSS2DRenderer();
  readonly #scene = new Scene();
  readonly #camera = new PerspectiveCamera(40, 1, 0.1, 500);
  readonly #controls: OrbitControls;
  readonly #assets: StageAssets = { glow: makeGlowTexture() };
  #size: Size = DEFAULT_SIZE;
  #motion: Motion;
  #touched = false;
  #shown: Scene3d | null = null;
  #content: SceneContent | null = null;
  #focused: string | null = null;
  #flight: Flight | null = null;
  #timer: Timer | null = null;

  constructor(
    host: HTMLElement,
    wiring: StageWiring,
    hooks: StageHooks,
    options: { readonly motion: Motion; readonly build: SceneBuilder },
  ) {
    this.#wiring = wiring;
    this.#hooks = hooks;
    this.#build = options.build;
    this.#motion = options.motion;
    this.#renderer = (wiring.makeRenderer ?? makeWebGLRenderer)();
    this.#renderer.setPixelRatio(globalThis.devicePixelRatio);
    this.#renderer.domElement.classList.add("flow-canvas");
    this.#labels.domElement.classList.add("flow-labels");
    host.prepend(this.#renderer.domElement, this.#labels.domElement);
    this.#scene.add(
      new HemisphereLight(0xffffff, 0x808080, 2),
      new DirectionalLight(0xffffff, 1.4),
    );
    this.#controls = new OrbitControls(this.#camera, this.#renderer.domElement);
    this.#controls.autoRotateSpeed = TURN_SPEED;
    this.#controls.addEventListener("change", this.#render);
    this.#listen("addEventListener");
    this.resize(this.#size);
    this.#turn();
  }

  /** The camera's target, which resizing keeps. */
  get target(): Vector3 {
    return this.#controls.target.clone();
  }

  /** Whether the scene turns on its own now. */
  get turning(): boolean {
    return this.#controls.autoRotate;
  }

  show(scene: Scene3d): void {
    const first = this.#content === null;
    this.#clear();
    const content = this.#build(scene, readPalette(this.#wiring.readToken), this.#assets);
    this.#shown = scene;
    this.#content = content;
    this.#scene.add(content.root);
    if (first) {
      this.#aim(content);
    }
    this.#mark();
    this.#render();
    this.#turn();
  }

  recolour(): void {
    if (this.#shown !== null) {
      this.show(this.#shown);
    }
  }

  focus(id: string | null): void {
    this.#focused = id;
    this.#mark();
    const anchor = id === null ? undefined : this.#content?.anchors.get(id);
    if (anchor !== undefined) {
      this.#fly(anchor);
    }
  }

  resize(size: Size): void {
    this.#size = size;
    this.#renderer.setSize(size.width, size.height);
    this.#labels.setSize(size.width, size.height);
    this.#camera.aspect = size.width / size.height;
    this.#camera.updateProjectionMatrix();
    this.#render();
  }

  setMotion(motion: Motion): void {
    this.#motion = motion;
    this.#turn();
  }

  dispose(): void {
    this.#timer?.cancel();
    this.#timer = null;
    this.#listen("removeEventListener");
    this.#controls.removeEventListener("change", this.#render);
    this.#controls.dispose();
    this.#clear();
    this.#assets.glow.dispose();
    this.#renderer.dispose();
    this.#renderer.domElement.remove();
    this.#labels.domElement.remove();
  }

  /** Add or remove, by `how`, the canvas's listeners: touches, double-clicks and WebGL lost. */
  #listen(how: "addEventListener" | "removeEventListener"): void {
    const canvas = this.#renderer.domElement;
    canvas[how]("pointerdown", this.#touch, true);
    canvas[how]("wheel", this.#touch, true);
    canvas[how]("dblclick", this.#pick);
    canvas[how]("webglcontextlost", this.#lose);
  }

  /** Draw the scene as the camera sees it now, its labels pinned over it. */
  readonly #render = (): void => {
    this.#renderer.render(this.#scene, this.#camera);
    this.#labels.render(this.#scene, this.#camera);
  };

  /** Stop turning for good, the scene first touched by the pointer or the wheel. */
  readonly #touch = (): void => {
    this.#touched = true;
    this.#turn();
  };

  /** Tell the host the item under a double-click, if one is. */
  readonly #pick = (event: Event): void => {
    const { clientX, clientY } = event as MouseEvent;
    const box = this.#renderer.domElement.getBoundingClientRect();
    const pointer = new Vector2(
      ((clientX - box.left) / this.#size.width) * 2 - 1,
      -((clientY - box.top) / this.#size.height) * 2 + 1,
    );
    const raycaster = new Raycaster();
    raycaster.setFromCamera(pointer, this.#camera);
    const [hit] = raycaster.intersectObjects([...(this.#content?.picks ?? [])], false);
    const item: unknown = hit?.object.userData.item;
    if (typeof item === "string") {
      this.#hooks.onPick(item);
    }
  };

  /** Tell the host WebGL is lost, so it draws in 2D. */
  readonly #lose = (event: Event): void => {
    event.preventDefault();
    this.#hooks.onLost();
  };

  /** Point the camera at `content`'s centre, from far enough to see all of it. */
  #aim(content: SceneContent): void {
    this.#controls.target.copy(content.centre);
    this.#camera.position.copy(CAMERA_START).multiplyScalar(content.reach).add(content.centre);
    this.#controls.update();
  }

  /** Mark the focused item's label selected, and no other. */
  #mark(): void {
    for (const [id, label] of this.#content?.labels ?? []) {
      label.classList.toggle(SELECTED, id === this.#focused);
    }
  }

  /** Fly the camera's target to `to`, at once while motion is reduced. */
  #fly(to: Vector3): void {
    const from = this.#controls.target.clone();
    const offset = this.#camera.position.clone().sub(from);
    if (this.#motion === "reduced") {
      this.#controls.target.copy(to);
      this.#camera.position.copy(to).add(offset);
      this.#controls.update();
      return;
    }
    this.#flight = { from, to: to.clone(), offset, start: null };
    this.#schedule();
  }

  /** Whether what it shows pulses: it has objects to, and the motion allows. */
  #isPulsing(): boolean {
    return this.#motion === "full" && this.#pulses.length > 0;
  }

  /** The objects what it shows pulses, if anything. */
  get #pulses(): readonly Object3D[] {
    return this.#content?.pulses ?? [];
  }

  /**
   * Turn while the motion allows and the scene's untouched, and pulse while the motion allows;
   * stop otherwise, the pulsing objects back at their size.
   */
  #turn(): void {
    this.#controls.autoRotate = isTurning(this.#motion, this.#touched);
    if (this.#controls.autoRotate || this.#isPulsing()) {
      this.#schedule();
      return;
    }
    if (this.#flight === null) {
      this.#timer?.cancel();
      this.#timer = null;
    }
    this.#rest();
  }

  /** Put the pulsing objects, if any, back at their size, and draw them so. */
  #rest(): void {
    if (this.#pulses.length === 0) {
      return;
    }
    for (const each of this.#pulses) {
      each.scale.setScalar(1);
    }
    this.#render();
  }

  /** Size the pulsing objects for `time`, while they pulse, and draw them so. */
  #pulse(time: number): void {
    if (!this.#isPulsing()) {
      return;
    }
    const scale = computePulseScale(time);
    for (const each of this.#pulses) {
      each.scale.setScalar(scale);
    }
    this.#render();
  }

  /** Ask for a frame, unless one is asked for. */
  #schedule(): void {
    this.#timer ??= this.#wiring.frames.next(this.#tick);
  }

  /**
   * Move a frame on at `time`: the flight, if any, the pulse, then the turn; again while any goes
   * on.
   */
  readonly #tick = (time: number): void => {
    this.#timer = null;
    this.#step(time);
    this.#pulse(time);
    this.#controls.update();
    if (this.#flight !== null || this.#controls.autoRotate || this.#isPulsing()) {
      this.#schedule();
    }
  };

  /** Move the flight, if any, on to `time`, ending it once its time is up. */
  #step(time: number): void {
    const flight = this.#flight;
    if (flight === null) {
      return;
    }
    flight.start ??= time;
    const share = Math.min(1, (time - flight.start) / FLY_MS);
    this.#controls.target.lerpVectors(flight.from, flight.to, computeFlightShare(share));
    this.#camera.position.copy(this.#controls.target).add(flight.offset);
    if (share === 1) {
      this.#flight = null;
    }
  }

  /** Take the content shown out of the scene, freeing it and its labels. */
  #clear(): void {
    const content = this.#content;
    if (content === null) {
      return;
    }
    this.#scene.remove(content.root);
    freeTree(content.root, new Set(Object.values(this.#assets)));
    this.#content = null;
  }
}
