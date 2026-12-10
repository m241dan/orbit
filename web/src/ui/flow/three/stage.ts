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
  Group,
  HemisphereLight,
  type Object3D,
  PerspectiveCamera,
  Raycaster,
  Scene,
  type Texture,
  Vector2,
  type Vector3,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CSS2DRenderer } from "three/addons/renderers/CSS2DRenderer.js";
import type { Timer } from "../../../link/clock";
import {
  type AreaSize,
  addNowToOutline,
  type CardArea,
  decideRefit,
  type Framed,
  fitScene,
  type Hold,
  measureBounds,
  measureMargin,
  type Refit,
  readCardArea,
  selectFitAngle,
} from "../../../view/flow/framing";
import type { Point3 } from "../../../view/flow/space3d";
import { DEFAULT_SIZE } from "../areaSize";
import type { Motion, Scene3d, SceneRenderer, Stage, StageHooks, StageWiring } from "./wiring";

/** The colour of a CSS variable, by its name. */
export type Palette = (token: string) => Color;

/**
 * What a part of a scene draws: its objects under `root`, those a double-click `picks`, each
 * naming its item in `userData.item`, those that pulse while the scene may move, `pulses`, where
 * each of its items sits, `anchors`, and each of its items' label elements, `labels`.
 */
export interface ScenePart {
  readonly root: Object3D;
  readonly picks: readonly Object3D[];
  readonly pulses: readonly Object3D[];
  readonly anchors: ReadonlyMap<string, Vector3>;
  readonly labels: ReadonlyMap<string, HTMLElement>;
}

/**
 * A part of a scene to draw, `key` naming it in its scene, `draw` drawing it. The stage keeps a
 * part it shows while its `sign`, saying all the part draws, stays the same; a part signed `null`
 * is drawn afresh on every show.
 */
export interface PlannedPart {
  readonly key: string;
  readonly sign: string | null;
  readonly draw: () => ScenePart;
}

/**
 * What a scene's builder makes: its `parts`, in order, and the points outlining their content,
 * `outline`, which the camera fits.
 */
export interface SceneContent {
  readonly parts: readonly PlannedPart[];
  readonly outline: readonly Point3[];
}

/**
 * What a stage makes once and lends each scene it builds, freeing it only as the stage goes: the
 * texture glows are drawn with, `glow`.
 */
export interface StageAssets {
  readonly glow: Texture;
}

/**
 * The content of a scene drawn whole as `part`, named `key`, drawn afresh on every show, its
 * content outlined by `outline`.
 */
export function makeWhole(key: string, part: ScenePart, outline: readonly Point3[]): SceneContent {
  return { parts: [{ key, sign: null, draw: () => part }], outline };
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

/** The cards over the scene, which the camera's fit keeps the scene clear of. */
const CARDS = ".flow-legend";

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

/** The cards over `host`, each as the share of the view of `size` it covers from its corner. */
function readCards(host: HTMLElement, size: AreaSize): readonly CardArea[] {
  const view = host.getBoundingClientRect();
  return [...host.querySelectorAll(CARDS)].flatMap((card) => {
    const box = card.getBoundingClientRect();
    const area = readCardArea(
      {
        left: box.left - view.left,
        top: box.top - view.top,
        right: box.right - view.left,
        bottom: box.bottom - view.top,
      },
      size,
    );
    return area === null ? [] : [area];
  });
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

/** The geometries, materials and textures under `root`, each once, but those in `kept`. */
function listTree(root: Object3D, kept: ReadonlySet<Disposable>): readonly Disposable[] {
  const found = new Set<Disposable>();
  root.traverse((each) => {
    for (const one of listHeld(each as Held)) {
      found.add(one);
    }
  });
  return [...found].filter((one) => !kept.has(one));
}

/** Take the labels under `root` off the page. */
function removeLabels(root: Object3D): void {
  root.traverse((each) => {
    (each as Held).element?.remove();
  });
}

/** A part the stage shows: what it was drawn from, `sign`, the part drawn, and what it `holds`. */
interface ShownPart {
  readonly sign: string | null;
  readonly part: ScenePart;
  readonly holds: readonly Disposable[];
}

/** Whether `shown` can stay for `planned`: it's planned again, signed, and its sign unchanged. */
function isKept(shown: ShownPart, planned: PlannedPart | undefined): boolean {
  return planned !== undefined && shown.sign !== null && planned.sign === shown.sign;
}

/** What the stage shows, gathered from its parts: what a double-click picks, the pulses, the anchors and labels, its centre and reach. */
interface Shown {
  readonly picks: readonly Object3D[];
  readonly pulses: readonly Object3D[];
  readonly anchors: ReadonlyMap<string, Vector3>;
  readonly labels: ReadonlyMap<string, HTMLElement>;
}

/** What `parts`, in order, show together. */
function collectShown(parts: readonly ScenePart[]): Shown {
  return {
    picks: parts.flatMap((part) => part.picks),
    pulses: parts.flatMap((part) => part.pulses),
    anchors: new Map(parts.flatMap((part) => [...part.anchors])),
    labels: new Map(parts.flatMap((part) => [...part.labels])),
  };
}

/** Where the now plane of `scene` stands, if it has one: Metro's and Trace's do, Orbital's none. */
function findNow(scene: Scene3d): Point3 | null {
  switch (scene.tab) {
    case "orbital":
      return null;
    case "metro":
      return scene.tunnel.now.at;
    case "trace":
      return scene.skyline.now?.at ?? null;
  }
}

/**
 * A stage in `host`, built with `wiring`, telling `hooks` of picks and WebGL lost, moving as
 * `motion` allows, its scenes built by `build`.
 */
export class ThreeStage implements Stage {
  readonly #host: HTMLElement;
  readonly #wiring: StageWiring;
  readonly #hooks: StageHooks;
  readonly #build: SceneBuilder;
  readonly #renderer: SceneRenderer;
  readonly #labels = new CSS2DRenderer();
  readonly #scene = new Scene();
  readonly #camera = new PerspectiveCamera(40, 1, 0.1, 500);
  readonly #controls: OrbitControls;
  readonly #assets: StageAssets = { glow: makeGlowTexture() };
  #size: AreaSize = DEFAULT_SIZE;
  #motion: Motion;
  #touched = false;
  #hold: Hold = "fitted";
  #framed: Framed | null = null;
  readonly #root = new Group();
  readonly #holders = new Map<Disposable, number>();
  #shown: Scene3d | null = null;
  #parts: ReadonlyMap<string, ShownPart> = new Map();
  #view: Shown | null = null;
  #focused: string | null = null;
  #flight: Flight | null = null;
  #timer: Timer | null = null;

  constructor(
    host: HTMLElement,
    wiring: StageWiring,
    hooks: StageHooks,
    options: { readonly motion: Motion; readonly build: SceneBuilder },
  ) {
    this.#host = host;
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
      this.#root,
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
    const content = this.#build(scene, readPalette(this.#wiring.readToken), this.#assets);
    this.#shown = scene;
    this.#place(content.parts);
    const placed = { tab: scene.tab, window: scene.window, now: findNow(scene) };
    const outline = addNowToOutline(content.outline, placed);
    const shown = { ...placed, bounds: measureBounds(outline) };
    const refit = decideRefit(this.#framed, this.#hold, shown);
    if (refit !== "keep") {
      this.#fit(shown, outline, refit);
    }
    this.#mark();
    this.#render();
    this.#turn();
  }

  recolour(): void {
    if (this.#shown !== null) {
      this.#clear();
      this.show(this.#shown);
    }
  }

  focus(id: string | null): void {
    this.#focused = id;
    this.#mark();
    const anchor = id === null ? undefined : this.#view?.anchors.get(id);
    if (anchor !== undefined) {
      this.#hold = "moved";
      this.#fly(anchor);
    }
  }

  resize(size: AreaSize): void {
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

  /**
   * Stop turning for good, the scene first touched by the pointer or the wheel, and keep the
   * camera where the user moves it.
   */
  readonly #touch = (): void => {
    this.#touched = true;
    this.#hold = "moved";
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
    const [hit] = raycaster.intersectObjects([...(this.#view?.picks ?? [])], false);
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

  /**
   * Fit the camera to `outline` of the scene `shown`, from the angle `refit` selects, its tab's or,
   * following now, its own, clear of the cards over the scene, ending any flight.
   */
  #fit(shown: Framed, outline: readonly Point3[], refit: Exclude<Refit, "keep">): void {
    const tab = shown.tab;
    const offset = this.#camera.position.clone().sub(this.#controls.target);
    const framing = fitScene(outline, {
      aspect: this.#camera.aspect,
      fov: this.#camera.fov,
      angle: selectFitAngle(refit, tab, [offset.x, offset.y, offset.z]),
      margin: measureMargin(tab, this.#size),
      cards: readCards(this.#host, this.#size),
    });
    this.#flight = null;
    this.#controls.target.set(...framing.target);
    this.#camera.position.set(...framing.position);
    this.#controls.update();
    this.#framed = shown;
    this.#hold = "fitted";
  }

  /** Mark the focused item's label selected, and no other. */
  #mark(): void {
    for (const [id, label] of this.#view?.labels ?? []) {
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
    return this.#view?.pulses ?? [];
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

  /**
   * Show `planned` in place of the parts shown: keep each part whose sign is unchanged, draw the
   * new and changed ones, and free those changed or gone.
   */
  #place(planned: readonly PlannedPart[]): void {
    const plans = new Map(planned.map((plan) => [plan.key, plan]));
    const shown = this.#parts;
    const kept = new Map([...shown].filter(([key, part]) => isKept(part, plans.get(key))));
    const parts = new Map(
      planned.map((plan) => [plan.key, kept.get(plan.key) ?? this.#draw(plan)] as const),
    );
    for (const [key, part] of shown) {
      if (parts.get(key) !== part) {
        this.#free(part);
      }
    }
    this.#parts = parts;
    this.#view = collectShown([...parts.values()].map((each) => each.part));
  }

  /** Draw `plan` into the scene, counting what it holds. */
  #draw(plan: PlannedPart): ShownPart {
    const part = plan.draw();
    const holds = listTree(part.root, new Set(Object.values(this.#assets)));
    for (const one of holds) {
      this.#holders.set(one, (this.#holders.get(one) ?? 0) + 1);
    }
    this.#root.add(part.root);
    return { sign: plan.sign, part, holds };
  }

  /**
   * Take `shown` out of the scene and its labels off the page, freeing each geometry, material
   * and texture it holds that no part left shown holds.
   */
  #free(shown: ShownPart): void {
    this.#root.remove(shown.part.root);
    removeLabels(shown.part.root);
    for (const one of shown.holds) {
      const left = (this.#holders.get(one) as number) - 1;
      if (left > 0) {
        this.#holders.set(one, left);
      } else {
        this.#holders.delete(one);
        one.dispose();
      }
    }
  }

  /** Take every part shown out of the scene, freeing them and their labels. */
  #clear(): void {
    for (const part of this.#parts.values()) {
      this.#free(part);
    }
    this.#parts = new Map();
    this.#view = null;
  }
}
