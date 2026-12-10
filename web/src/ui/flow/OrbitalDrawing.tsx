import { useRef } from "react";
import { cutLabel } from "../../view/flow/metro";
import {
  ARC_LEGEND,
  CORE_LABEL,
  CORE_RADIUS,
  findArcSector,
  findBend,
  fitRingLabels,
  ORBITAL_LEGEND,
  ORBITAL_RINGS,
  type Orbital,
  type OrbitalAgent,
  type OrbitalArc,
  type OrbitalPoint,
  type OrbitalRing,
  type OrbitalSpoke,
  wordCoreCount,
} from "../../view/flow/orbital";
import { type Size, useAreaSize } from "./areaSize";

/** The room kept around the outer ring for the spokes' labels, across and down. */
const LABEL_ROOM_X = 150;
const LABEL_ROOM_Y = 56;

/** The smallest the outer ring's unit radius gets, however small the area. */
const MIN_RADIUS = 80;

/** The radius of the outer ring. */
const OUTER_RADIUS = Math.max(...ORBITAL_RINGS.map(({ radius }) => radius));

/** How far past the outer ring a spoke's guide runs, and its label sits. */
const GUIDE_OVERRUN = 0.06;
const LABEL_GAP = 14;

/** How many characters a spoke's label may take before it's cut with an ellipsis. */
const LABEL_CHARS = 22;

/** Each ring's colour, a role hue. */
const RING_COLOURS: Readonly<Record<OrbitalRing, string>> = {
  code: "var(--role-2)",
  verify: "var(--role-3)",
  lenses: "var(--role-4)",
  merge: "var(--role-1)",
};

/** How the unit polar coordinates of a drawing land on the area: its centre and unit radius. */
interface Scale {
  readonly cx: number;
  readonly cy: number;
  readonly unit: number;
}

/** A point in pixels. */
interface Pixel {
  readonly x: number;
  readonly y: number;
}

/** How a drawing scales to `size`: centred, its outer ring clear of the labels around it. */
function layOrbital(size: Size): Scale {
  const across = (size.width - 2 * LABEL_ROOM_X) / 2;
  const down = (size.height - 2 * LABEL_ROOM_Y) / 2;
  return {
    cx: size.width / 2,
    cy: size.height / 2,
    unit: Math.max(MIN_RADIUS, Math.min(across, down)),
  };
}

/** Where `point` lands under `scale`, its angle clockwise from the top. */
function place(point: OrbitalPoint, scale: Scale): Pixel {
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

/** Which way a label at `angle` runs from its point: right of the top, left of it, or centred. */
function anchorLabel(angle: number): "start" | "end" | "middle" {
  const across = Math.sin((angle * Math.PI) / 180);
  if (Math.abs(across) < 0.2) {
    return "middle";
  }
  return across > 0 ? "start" : "end";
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
  const scale = layOrbital(size);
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
  readonly scale: Scale;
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
function Core({ count, scale }: { readonly count: number; readonly scale: Scale }) {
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
 * its space with the whole in its tooltip, its note under it; `chosen` emphasised, a click told
 * to `onTask`.
 */
function Spoke({
  spoke,
  scale,
  chosen,
  onTask,
}: {
  readonly spoke: OrbitalSpoke;
  readonly scale: Scale;
  readonly chosen: boolean;
  readonly onTask: (id: string) => void;
}) {
  const { angle } = spoke;
  const from = place({ angle, radius: CORE_RADIUS }, scale);
  const guide = place({ angle, radius: OUTER_RADIUS + GUIDE_OVERRUN }, scale);
  const reached = place({ angle, radius: spoke.radius }, scale);
  const label = place(
    { angle, radius: OUTER_RADIUS + GUIDE_OVERRUN + LABEL_GAP / scale.unit },
    scale,
  );
  const colour = pickSpokeColour(spoke);
  const anchor = anchorLabel(angle);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click selects the task, as j/k do.
    <g
      className={`orbital-spoke${chosen ? " chosen" : ""}`}
      data-task={spoke.id}
      data-outcome={spoke.outcome}
      aria-current={chosen ? "true" : undefined}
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
      <text className="orbital-label" x={label.x} y={label.y + 4} textAnchor={anchor}>
        {cutLabel(spoke.label, LABEL_CHARS)}
      </text>
      {spoke.note === null ? null : (
        <text className="orbital-note" x={label.x} y={label.y + 18} textAnchor={anchor}>
          {spoke.note}
        </text>
      )}
    </g>
  );
}

/** A fix's dashed amber `arc`, sweeping round the core, an arrow at its own spoke. */
function Arc({ arc, scale }: { readonly arc: OrbitalArc; readonly scale: Scale }) {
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
function AgentDot({ agent, scale }: { readonly agent: OrbitalAgent; readonly scale: Scale }) {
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
  const top = height - 24 - (ORBITAL_RINGS.length + 2) * 18;
  return (
    <g className="orbital-legend">
      <text className="orbital-legend-head" x={24} y={top}>
        {ORBITAL_LEGEND}
      </text>
      {ORBITAL_RINGS.map(({ ring, label }, at) => (
        <g key={ring}>
          <circle cx={30} cy={top + 18 * (at + 1)} r={5} style={{ fill: RING_COLOURS[ring] }} />
          <text className="orbital-legend-text" x={42} y={top + 18 * (at + 1) + 4}>
            {label}
          </text>
        </g>
      ))}
      <text
        className="orbital-legend-text orbital-legend-arc"
        x={24}
        y={top + 18 * (ORBITAL_RINGS.length + 1) + 4}
      >
        {ARC_LEGEND}
      </text>
    </g>
  );
}
