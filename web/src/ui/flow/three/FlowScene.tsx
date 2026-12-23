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
 * Marked `data-drawn` once the stage has rendered its first frame; the stage is disposed as it
 * unmounts.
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

type Drawn = "waiting" | "drawn";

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

function useRecolour(stage: Stage | null, theme: Theme): void {
  const drawnIn = useRef(theme);
  useEffect(() => {
    if (drawnIn.current !== theme) {
      drawnIn.current = theme;
      stage?.recolour();
    }
  }, [stage, theme]);
}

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
