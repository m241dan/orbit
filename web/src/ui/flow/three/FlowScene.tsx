import { memo, type ReactNode, useEffect, useRef, useState } from "react";
import type { Theme } from "../../../view/theme";
import { useAreaSize } from "../areaSize";
import {
  type Motion,
  REDUCED_MOTION_QUERY,
  type Scene3d,
  type SceneWiring,
  type Stage,
  type StageHooks,
} from "./wiring";

/**
 * Flow's 3D host: `scene` drawn on a canvas filling the drawing area, with its labels over it and
 * `children`, such as a legend, over both, the camera fitting the scene clear of them as it builds, the item `chosen` marked and flown to, in the colours of
 * the `theme` shown, drawn again in the new theme's as it changes; Three.js loaded
 * through `wiring` as it first shows, moving unless the user asks for reduced motion; an item
 * double-clicked told to `onPick`, and WebGL lost, or the 3D code failing to load, to `onLost`;
 * marked `data-drawn` once the stage has rendered its first frame; everything it made freed as
 * it goes.
 */
export const FlowScene = memo(function FlowScene({
  scene,
  chosen,
  label,
  theme,
  wiring,
  onPick,
  onLost,
  children,
}: {
  readonly scene: Scene3d;
  readonly chosen: string | null;
  readonly label: string;
  readonly theme: Theme;
  readonly wiring: SceneWiring;
  readonly onPick: (id: string) => void;
  readonly onLost: () => void;
  readonly children?: ReactNode;
}) {
  const host = useRef<HTMLElement>(null);
  const size = useAreaSize(host);
  const motion = useMotion(wiring);
  const stage = useStage(host, wiring, { onPick, onLost }, motion);
  // Sized before it first shows, so the camera's first fit is for the area's own shape.
  useEffect(() => stage?.resize(size), [stage, size]);
  const drawn = useShown(stage, scene);
  useEffect(() => stage?.focus(chosen), [stage, chosen]);
  useEffect(() => stage?.setMotion(motion), [stage, motion]);
  useRecolour(stage, theme);
  return (
    <figure
      className="flow-scene"
      ref={host}
      aria-label={label}
      data-drawn={drawn === "drawn" ? "true" : undefined}
    >
      {children}
    </figure>
  );
});

/** Whether a stage has rendered a frame: `drawn` once it has, `waiting` before. */
type Drawn = "waiting" | "drawn";

/** Have `stage`, once open, show `scene` as it changes; whether it has rendered a frame yet. */
function useShown(stage: Stage | null, scene: Scene3d): Drawn {
  const [drawn, setDrawn] = useState<Drawn>("waiting");
  useEffect(() => {
    if (stage !== null) {
      stage.show(scene);
      setDrawn("drawn");
    }
  }, [stage, scene]);
  return drawn;
}

/**
 * Have `stage` draw what it shows again as `theme` changes from the theme it was drawn in; a
 * stage opening after a change reads the new colours as it first shows.
 */
function useRecolour(stage: Stage | null, theme: Theme): void {
  const drawnIn = useRef(theme);
  useEffect(() => {
    if (drawnIn.current !== theme) {
      drawnIn.current = theme;
      stage?.recolour();
    }
  }, [stage, theme]);
}

/** How the scene may move, as `wiring`'s media says of reduced motion, now and as it changes. */
function useMotion(wiring: SceneWiring): Motion {
  const [motion, setMotion] = useState<Motion>(() =>
    wiring.media.matches(REDUCED_MOTION_QUERY) ? "reduced" : "full",
  );
  useEffect(
    () =>
      wiring.media.watch(REDUCED_MOTION_QUERY, (reduced) =>
        setMotion(reduced ? "reduced" : "full"),
      ),
    [wiring],
  );
  return motion;
}

/**
 * The stage open in the element `host` holds, once `wiring` has loaded Three.js, telling the
 * latest `hooks`, moving as `motion` allows as it opens; none until then, and `onLost` told when
 * loading or opening fails. It's disposed as the host goes.
 */
function useStage(
  host: { readonly current: HTMLElement | null },
  wiring: SceneWiring,
  hooks: StageHooks,
  motion: Motion,
): Stage | null {
  const [stage, setStage] = useState<Stage | null>(null);
  const latest = useRef({ hooks, motion });
  useEffect(() => {
    latest.current = { hooks, motion };
  });
  useEffect(() => {
    const told: StageHooks = {
      onPick: (id) => latest.current.hooks.onPick(id),
      onLost: () => latest.current.hooks.onLost(),
    };
    const opening = { stage: null as Stage | null, gone: false };
    wiring
      .load()
      .then((kit) => {
        if (!opening.gone) {
          opening.stage = kit.openStage(
            host.current as HTMLElement,
            wiring.stage,
            told,
            latest.current.motion,
          );
          setStage(opening.stage);
        }
      })
      .catch(() => {
        if (!opening.gone) {
          told.onLost();
        }
      });
    return () => {
      opening.gone = true;
      opening.stage?.dispose();
    };
  }, [host, wiring]);
  return stage;
}
