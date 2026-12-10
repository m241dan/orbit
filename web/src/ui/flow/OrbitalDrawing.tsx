import { useMemo, useRef } from "react";
import { ORBITAL_LABEL_CHARS } from "../../view/flow/labels";
import {
  ARC_LEGEND,
  CORE_LABEL,
  CORE_RADIUS,
  findArcSector,
  findBend,
  findLegendBox,
  fitRingLabels,
  GUIDE_OVERRUN,
  LEGEND_INSET,
  LEGEND_ROW,
  layOrbitalArea,
  ORBITAL_LEGEND,
  ORBITAL_RINGS,
  type Orbital,
  type OrbitalAgent,
  type OrbitalArc,
  type OrbitalPoint,
  type OrbitalRing,
  type OrbitalScale,
  type OrbitalSpoke,
  OUTER_RADIUS,
  placeLegend,
  placeSpokeLabel,
  wordCoreCount,
} from "../../view/flow/orbital";
import { cutText } from "../../view/wording";
import { useAreaSize } from "./areaSize";

/** Each ring's colour, a role hue. */
const RING_COLOURS: Readonly<Record<OrbitalRing, string>> = {
  code: "var(--role-2)",
  verify: "var(--role-3)",
  lenses: "var(--role-4)",
  merge: "var(--role-1)",
};

/** A point in pixels. */
interface Pixel {
  readonly x: number;
  readonly y: number;
}

/** Where `point` lands under `scale`, its angle clockwise from the top. */
function place(point: OrbitalPoint, scale: OrbitalScale): Pixel {
  const turn = (point.angle * Math.PI) / 180;
  return {
    x: scale.cx + Math.sin(turn) * point.radius * scale.unit,
    y: scale.cy - Math.cos(turn) * point.radius * scale.unit,
  };
}

/** The colour of `spoke`: the error's when it failed, the ok's once landed, else its ring's. */
function pickSpokeColour(spoke: OrbitalSpoke): string {
  if (spoke.outcome === "failed") {
    return "var(--error)";
  }
  if (spoke.outcome === "landed") {
    return "var(--ok)";
  }
  return spoke.ring === null ? "var(--fg-faint)" : RING_COLOURS[spoke.ring];
}

/**
 * The Orbital tab's drawing of `orbital`, an SVG scaled to its area's size and redrawn on resize:
 * the rings, labelled in their clear gap, the core glowing softly, a spoke per task, the task `chosen` emphasised,
 * the fixes' dashed arcs, the agents' dots and the legend; a click on a spoke told to `onTask`.
 */
export function OrbitalDrawing({
  orbital,
  chosen,
  onTask,
}: {
  readonly orbital: Orbital;
  readonly chosen: string | null;
  readonly onTask: (id: string) => void;
}) {
  const area = useRef<HTMLDivElement>(null);
  const size = useAreaSize(area);
  // The layout's search is the costliest work here, so a change of `chosen` alone skips it. It
  // memoises on the plain numbers and rebuilds `{ width, height }` from them, since a resize to the
  // same size hands back a new `size` object that would rerun the search.
  const { width, height } = size;
  const scale = useMemo(
    () => layOrbitalArea({ width, height }, orbital.spokes, findLegendBox(height)),
    [width, height, orbital.spokes],
  );
  return (
    <div className="orbital" ref={area}>
      <svg
        className="orbital-map"
        width={size.width}
        height={size.height}
        viewBox={`0 0 ${size.width} ${size.height}`}
        role="img"
        aria-label="Orbital"
      >
        <defs>
          <radialGradient id="orbital-glow">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.35} />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
          </radialGradient>
          <marker
            id="orbital-arrow"
            viewBox="0 0 10 10"
            refX={8}
            refY={5}
            markerWidth={6}
            markerHeight={6}
            orient="auto-start-reverse"
          >
            <path d="M0,0 L10,5 L0,10 z" fill="var(--warn)" />
          </marker>
        </defs>
        <Rings
          angle={orbital.ringLabelAngle}
          fitting={fitRingLabels(
            orbital.ringLabelAngle,
            orbital.spokes.map((spoke) => spoke.angle),
            orbital.arcs.map(findArcSector),
            scale.unit,
          )}
          scale={scale}
        />
        <Core count={orbital.count} scale={scale} />
        {orbital.spokes.map((spoke) => (
          <Spoke
            key={spoke.id}
            spoke={spoke}
            scale={scale}
            chosen={spoke.id === chosen}
            onTask={onTask}
          />
        ))}
        {orbital.arcs.map((arc) => (
          <Arc key={arc.fix} arc={arc} scale={scale} />
        ))}
        {orbital.agents.map((agent) => (
          <AgentDot key={agent.agent} agent={agent} scale={scale} />
        ))}
        <Legend height={size.height} />
      </svg>
    </div>
  );
}

/** Whether a ring's label at `angle` sits on the lower half, where it's turned to read upright. */
function isLower(angle: number): boolean {
  return angle > 90 && angle < 270;
}

/**
 * Each ring, dashed in its colour, and the label of each ring `fitting` centred on it at `angle`,
 * along the ring and just outside it, turned to read upright on the lower half.
 */
function Rings({
  angle,
  fitting,
  scale,
}: {
  readonly angle: number;
  readonly fitting: readonly OrbitalRing[];
  readonly scale: OrbitalScale;
}) {
  const lower = isLower(angle);
  const turn = lower ? angle - 180 : angle;
  return (
    <g className="orbital-rings">
      {ORBITAL_RINGS.map(({ ring, label, radius }) => {
        const at = place({ angle, radius }, scale);
        return (
          <g key={ring} style={{ stroke: RING_COLOURS[ring], fill: RING_COLOURS[ring] }}>
            <circle className="orbital-ring" cx={scale.cx} cy={scale.cy} r={radius * scale.unit} />
            {fitting.includes(ring) && (
              <text
                className="orbital-ring-label"
                x={at.x}
                y={at.y}
                dy={lower ? 13 : -5}
                textAnchor="middle"
                transform={`rotate(${turn} ${at.x} ${at.y})`}
              >
                {label}
              </text>
            )}
          </g>
        );
      })}
    </g>
  );
}

/** The core, glowing softly and still: `Plan`, and the `count` of tasks shown. */
function Core({ count, scale }: { readonly count: number; readonly scale: OrbitalScale }) {
  const radius = CORE_RADIUS * scale.unit;
  return (
    <g className="orbital-core">
      <circle cx={scale.cx} cy={scale.cy} r={radius * 2} fill="url(#orbital-glow)" />
      <circle className="orbital-core-disc" cx={scale.cx} cy={scale.cy} r={radius} />
      <text className="orbital-core-label" x={scale.cx} y={scale.cy - 2} textAnchor="middle">
        {CORE_LABEL}
      </text>
      <text className="orbital-core-count" x={scale.cx} y={scale.cy + 14} textAnchor="middle">
        {wordCoreCount(count)}
      </text>
    </g>
  );
}

/** The rings a spoke reaching `ring` has passed, from Code out to that ring; none before Code. */
function listPassed(ring: OrbitalRing | null): typeof ORBITAL_RINGS {
  const reached = ORBITAL_RINGS.findIndex((each) => each.ring === ring);
  return ORBITAL_RINGS.slice(0, reached + 1);
}

/**
 * The spoke of `spoke`: a faint guide out past the outer ring, the line in its colour from the
 * core to the ring its task reached, a small dot in each passed ring's colour, its node there, and its label past the outer ring, cut to
 * its space with the whole in its tooltip, its note under it, all as strong as its fade; `chosen`
 * emphasised, a click told to `onTask`.
 */
function Spoke({
  spoke,
  scale,
  chosen,
  onTask,
}: {
  readonly spoke: OrbitalSpoke;
  readonly scale: OrbitalScale;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  const { angle } = spoke;
  const from = place({ angle, radius: CORE_RADIUS }, scale);
  const guide = place({ angle, radius: OUTER_RADIUS + GUIDE_OVERRUN }, scale);
  const reached = place({ angle, radius: spoke.radius }, scale);
  const label = placeSpokeLabel(spoke, scale);
  const colour = pickSpokeColour(spoke);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the task, as j/k do.
    <g
      className={`orbital-spoke${chosen ? " chosen" : ""}`}
      data-task={spoke.id}
      data-outcome={spoke.outcome}
      aria-current={chosen ? "true" : undefined}
      opacity={spoke.fade}
      onClick={() => onTask(spoke.id)}
    >
      <title>{spoke.label}</title>
      <line className="orbital-guide" x1={from.x} y1={from.y} x2={guide.x} y2={guide.y} />
      <line
        className="orbital-reach"
        x1={from.x}
        y1={from.y}
        x2={reached.x}
        y2={reached.y}
        style={{ stroke: colour }}
      />
      {listPassed(spoke.ring).map(({ ring, radius }) => {
        const at = place({ angle, radius }, scale);
        return (
          <circle
            key={ring}
            className="orbital-pass"
            data-ring={ring}
            cx={at.x}
            cy={at.y}
            r={4}
            style={{ fill: RING_COLOURS[ring] }}
          />
        );
      })}
      <circle
        className="orbital-node"
        cx={reached.x}
        cy={reached.y}
        r={7}
        style={{ fill: colour }}
      />
      <text className="orbital-label" x={label.x} y={label.y} textAnchor={label.anchor}>
        {cutText(spoke.label, ORBITAL_LABEL_CHARS)}
      </text>
      {label.noteY === null ? null : (
        <text className="orbital-note" x={label.x} y={label.noteY} textAnchor={label.anchor}>
          {spoke.note}
        </text>
      )}
    </g>
  );
}

/** A fix's dashed amber `arc`, sweeping round the core, an arrow at its own spoke. */
function Arc({ arc, scale }: { readonly arc: OrbitalArc; readonly scale: OrbitalScale }) {
  const start = place(arc.start, scale);
  const end = place(arc.end, scale);
  const bend = place(findBend(arc.start, arc.end), scale);
  return (
    <path
      className="orbital-arc"
      data-fix={arc.fix}
      data-from={arc.from}
      data-to={arc.to}
      d={`M${start.x},${start.y} Q${bend.x},${bend.y} ${end.x},${end.y}`}
      markerEnd="url(#orbital-arrow)"
    />
  );
}

/** A running `agent`'s dot on its task's spoke at its stage's ring, labelled with the agent. */
function AgentDot({
  agent,
  scale,
}: {
  readonly agent: OrbitalAgent;
  readonly scale: OrbitalScale;
}) {
  const at = place(agent.at, scale);
  return (
    <g className="orbital-agent" data-agent={agent.agent}>
      <circle
        className="orbital-dot"
        cx={at.x}
        cy={at.y}
        r={5}
        style={{ fill: RING_COLOURS[agent.ring] }}
      />
      <text className="orbital-agent-label" x={at.x} y={at.y + 16} textAnchor="middle">
        {agent.agent}
      </text>
    </g>
  );
}

/** The legend at the foot of the area, `height` tall: what each mark is, the rings' colours. */
function Legend({ height }: { readonly height: number }) {
  const top = placeLegend(height);
  return (
    <g className="orbital-legend">
      <text className="orbital-legend-head" x={LEGEND_INSET} y={top}>
        {ORBITAL_LEGEND}
      </text>
      {ORBITAL_RINGS.map(({ ring, label }, at) => (
        <g key={ring}>
          <circle
            cx={LEGEND_INSET + 6}
            cy={top + LEGEND_ROW * (at + 1)}
            r={5}
            style={{ fill: RING_COLOURS[ring] }}
          />
          <text
            className="orbital-legend-text"
            x={LEGEND_INSET + 18}
            y={top + LEGEND_ROW * (at + 1) + 4}
          >
            {label}
          </text>
        </g>
      ))}
      <text
        className="orbital-legend-text orbital-legend-arc"
        x={LEGEND_INSET}
        y={top + LEGEND_ROW * (ORBITAL_RINGS.length + 1) + 4}
      >
        {ARC_LEGEND}
      </text>
    </g>
  );
}
