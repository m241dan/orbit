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

export type Palette = (token: string) => Color;

/** Each object in `picks` names its item in `userData.item`. */
export interface ScenePart {
  readonly root: Object3D;
  readonly picks: readonly Object3D[];
  readonly pulses: readonly Object3D[];
  readonly anchors: ReadonlyMap<string, Vector3>;
  readonly labels: ReadonlyMap<string, HTMLElement>;
}

/**
 * The stage keeps a part it shows while its `sign` stays the same; a part signed `null` is drawn
 * afresh on every show.
 */
export interface PlannedPart {
  readonly key: string;
  readonly sign: string | null;
  readonly draw: () => ScenePart;
}

export interface SceneContent {
  readonly parts: readonly PlannedPart[];
  readonly outline: readonly Point3[];
}

/**
 * Made once and lent to each scene the stage builds, and freed only as the stage goes, so a scene
 * never disposes them.
 */
export interface StageAssets {
  readonly glow: Texture;
}

export function makeWhole(key: string, part: ScenePart, outline: readonly Point3[]): SceneContent {
  return { parts: [{ key, sign: null, draw: () => part }], outline };
}

export type SceneBuilder = (scene: Scene3d, palette: Palette, assets: StageAssets) => SceneContent;

export const FLY_MS = 600;

const TURN_SPEED = 0.35;

const PULSE_MS = 1400;
const PULSE_SWELL = 0.4;

const FALLBACK_COLOUR = "#888888";

const SELECTED = "sel";

const CARDS = ".flow-legend";

const GLOW_PIXELS = 32;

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

export function makeWebGLRenderer(): SceneRenderer {
  return new WebGLRenderer({ antialias: true, alpha: true });
}

export function readPalette(readToken: (name: string) => string): Palette {
  return (token) => new Color(readToken(token) || FALLBACK_COLOUR);
}

interface Flight {
  readonly from: Vector3;
  readonly to: Vector3;
  readonly offset: Vector3;
  start: number | null;
}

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

function isTurning(motion: Motion, touched: boolean): boolean {
  return motion === "full" && !touched;
}

export function computePulseScale(time: number): number {
  return 1 + (PULSE_SWELL * (1 - Math.cos((2 * Math.PI * time) / PULSE_MS))) / 2;
}

function computeFlightShare(share: number): number {
  return share < 0.5 ? 2 * share * share : 1 - (-2 * share + 2) ** 2 / 2;
}

interface Disposable {
  dispose(): void;
}

type Held = Partial<{
  geometry: Disposable;
  material: (Disposable & { map?: Disposable | null }) | Disposable[];
  element: HTMLElement;
}>;

function listHeld({ geometry, material }: Held): Disposable[] {
  const materials = [material ?? []].flat() as (Disposable & { map?: Disposable | null })[];
  return [geometry ?? [], ...materials.flatMap((one) => [one.map ?? [], one])].flat();
}

function listTree(root: Object3D, kept: ReadonlySet<Disposable>): readonly Disposable[] {
  const found = new Set<Disposable>();
  root.traverse((each) => {
    for (const one of listHeld(each as Held)) {
      found.add(one);
    }
  });
  return [...found].filter((one) => !kept.has(one));
}

function removeLabels(root: Object3D): void {
  root.traverse((each) => {
    (each as Held).element?.remove();
  });
}

interface ShownPart {
  readonly sign: string | null;
  readonly part: ScenePart;
  readonly holds: readonly Disposable[];
}

function isKept(shown: ShownPart, planned: PlannedPart | undefined): boolean {
  return planned !== undefined && shown.sign !== null && planned.sign === shown.sign;
}

interface Shown {
  readonly picks: readonly Object3D[];
  readonly pulses: readonly Object3D[];
  readonly anchors: ReadonlyMap<string, Vector3>;
  readonly labels: ReadonlyMap<string, HTMLElement>;
}

function collectShown(parts: readonly ScenePart[]): Shown {
  return {
    picks: parts.flatMap((part) => part.picks),
    pulses: parts.flatMap((part) => part.pulses),
    anchors: new Map(parts.flatMap((part) => [...part.anchors])),
    labels: new Map(parts.flatMap((part) => [...part.labels])),
  };
}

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

  get target(): Vector3 {
    return this.#controls.target.clone();
  }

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

  #listen(how: "addEventListener" | "removeEventListener"): void {
    const canvas = this.#renderer.domElement;
    canvas[how]("pointerdown", this.#touch, true);
    canvas[how]("wheel", this.#touch, true);
    canvas[how]("dblclick", this.#pick);
    canvas[how]("webglcontextlost", this.#lose);
  }

  readonly #render = (): void => {
    this.#renderer.render(this.#scene, this.#camera);
    this.#labels.render(this.#scene, this.#camera);
  };

  readonly #touch = (): void => {
    this.#touched = true;
    this.#hold = "moved";
    this.#turn();
  };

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

  readonly #lose = (event: Event): void => {
    event.preventDefault();
    this.#hooks.onLost();
  };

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

  #mark(): void {
    for (const [id, label] of this.#view?.labels ?? []) {
      label.classList.toggle(SELECTED, id === this.#focused);
    }
  }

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

  #isPulsing(): boolean {
    return this.#motion === "full" && this.#pulses.length > 0;
  }

  get #pulses(): readonly Object3D[] {
    return this.#view?.pulses ?? [];
  }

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

  #rest(): void {
    if (this.#pulses.length === 0) {
      return;
    }
    for (const each of this.#pulses) {
      each.scale.setScalar(1);
    }
    this.#render();
  }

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

  #schedule(): void {
    this.#timer ??= this.#wiring.frames.next(this.#tick);
  }

  readonly #tick = (time: number): void => {
    this.#timer = null;
    this.#step(time);
    this.#pulse(time);
    this.#controls.update();
    if (this.#flight !== null || this.#controls.autoRotate || this.#isPulsing()) {
      this.#schedule();
    }
  };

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

  #draw(plan: PlannedPart): ShownPart {
    const part = plan.draw();
    const holds = listTree(part.root, new Set(Object.values(this.#assets)));
    for (const one of holds) {
      this.#holders.set(one, (this.#holders.get(one) ?? 0) + 1);
    }
    this.#root.add(part.root);
    return { sign: plan.sign, part, holds };
  }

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

  #clear(): void {
    for (const part of this.#parts.values()) {
      this.#free(part);
    }
    this.#parts = new Map();
    this.#view = null;
  }
}
