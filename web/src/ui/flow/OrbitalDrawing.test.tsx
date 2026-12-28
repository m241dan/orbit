import { fireEvent, render } from "@testing-library/react";
import type { TaskState } from "../../protocol";
import { makeScenario, NOTHING_HELD } from "../../testing/flow";
import { FakeResizeObserver } from "../../testing/resize";
import { selectFlowTasks } from "../../view/flow/filters";
import {
  ARC_LEGEND,
  buildOrbital,
  findArcSector,
  findLegendBox,
  layOrbitalArea,
  listPasses,
  ORBITAL_LEGEND,
  ORBITAL_RINGS,
  type Orbital,
  type OrbitalArc,
  type OrbitalSpoke,
  OUTER_RADIUS,
  placeLegend,
  placeSpokeLabel,
} from "../../view/flow/orbital";
import { buildScenarioIndex } from "../../view/flow/scenarioGate";
import { OrbitalDrawing } from "./OrbitalDrawing";

vi.mock("../../view/flow/orbital", async (importOriginal) => {
  const view = await importOriginal<typeof import("../../view/flow/orbital")>();
  return { ...view, layOrbitalArea: vi.fn(view.layOrbitalArea) };
});

function buildFor(
  tasks: readonly TaskState[],
  agentTasks: ReadonlyMap<string, string> = new Map(),
): Orbital {
  const context = { ...NOTHING_HELD, agentTasks };
  return buildOrbital(selectFlowTasks(tasks, "all", context), context);
}

function draw(orbital: Orbital, chosen: string | null = null, onTask = (_id: string) => undefined) {
  return render(<OrbitalDrawing orbital={orbital} chosen={chosen} onTask={onTask} />).container;
}

function findSpoke(container: HTMLElement, id: string): Element {
  return container.querySelector(`.orbital-spoke[data-task="${id}"]`) as Element;
}

function findColour(container: HTMLElement, id: string): string {
  const line = findSpoke(container, id).querySelector(".orbital-reach") as SVGElement;
  return line.style.stroke;
}

afterEach(() => {
  vi.restoreAllMocks();
});

const FIX_FILED: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "token bucket" } },
  {
    id: "9",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    findings: [{ id: "F1", lens: "security", title: "Clock", task: "14" }],
    task: { prompt: "Review", role: "security-reviewer" },
  },
  { id: "14", status: "running", task: { prompt: "clock skew" } },
  { id: "15", status: "error", task: { prompt: "boundary" } },
  { id: "16", status: "pending", task: { prompt: "queued" } },
];

test("the rings read Code to Merge pass, and the core Plan with the count of tasks", () => {
  const container = draw(buildFor(FIX_FILED));

  expect(
    [...container.querySelectorAll(".orbital-ring-label")].map((ring) => ring.textContent),
  ).toEqual(["Code", "Verify", "Lenses", "Prove", "Merge pass"]);
  expect(container.querySelector(".orbital-core-label")?.textContent).toBe("Plan");
  expect(container.querySelector(".orbital-core-count")?.textContent).toBe("4 tasks");
});

test("each ring's label sits on its ring at the drawing's clear angle", () => {
  const orbital = buildFor(FIX_FILED);
  const container = draw(orbital);
  const angles = [...container.querySelectorAll(".orbital-rings > g")].map((ring) => {
    const circle = ring.querySelector(".orbital-ring") as Element;
    const label = ring.querySelector(".orbital-ring-label") as Element;
    const at = (element: Element, name: string) => Number(element.getAttribute(name));
    const turn = Math.atan2(at(label, "x") - at(circle, "cx"), at(circle, "cy") - at(label, "y"));
    return (((turn * 180) / Math.PI + 360) % 360).toFixed(3);
  });

  expect(angles).toEqual(Array(5).fill(orbital.ringLabelAngle.toFixed(3)));
});

test("a ring label that would cross a spoke isn't drawn, though its ring is", () => {
  const orbital = { ...buildFor(FIX_FILED), ringLabelAngle: 0 };
  const container = draw(orbital);

  expect(container.querySelectorAll(".orbital-ring")).toHaveLength(5);
  expect(container.querySelectorAll(".orbital-ring-label")).toHaveLength(0);
});

test("a ring label inside a fix arc's sector isn't drawn, though it would clear every spoke", () => {
  const filed = buildFor(FIX_FILED);
  const sector = findArcSector(filed.arcs[0] as OrbitalArc);
  const orbital = { ...filed, ringLabelAngle: (sector.start + sector.end) / 2 };
  const container = draw(orbital);
  const unarced = draw({ ...orbital, arcs: [] });

  expect(container.querySelectorAll(".orbital-ring")).toHaveLength(5);
  expect(container.querySelectorAll(".orbital-ring-label")).toHaveLength(0);
  expect(unarced.querySelectorAll(".orbital-ring-label")).toHaveLength(5);
});

test("a ring label in the lower half is turned to read upright", () => {
  const orbital = { ...buildFor(FIX_FILED), ringLabelAngle: 225 };
  const label = draw(orbital).querySelector(".orbital-ring-label");

  expect(label?.getAttribute("transform")).toMatch(/^rotate\(45 /);
});

test("a spoke whose stage passed Verify draws a dot on the Code and Verify rings, and none on rings it hasn't reached", () => {
  const container = draw(
    buildFor([
      { id: "7", status: "completed", task: { prompt: "token bucket" } },
      {
        id: "9",
        status: "running",
        queued_as: "review",
        reviewed: ["7"],
        task: { prompt: "Review", role: "bugs-reviewer" },
      },
      { id: "16", status: "pending", task: { prompt: "queued" } },
    ]),
  );
  const passed = (id: string) =>
    [...findSpoke(container, id).querySelectorAll(".orbital-pass")].map((dot) => [
      dot.getAttribute("data-ring"),
      (dot as SVGElement).style.fill,
    ]);

  expect(passed("7")).toEqual([
    ["code", "var(--role-2)"],
    ["verify", "var(--role-3)"],
    ["lenses", "var(--role-4)"],
  ]);
  expect(passed("16")).toEqual([]);
});

test("a spoke is red when its task failed, green once landed, its ring's colour on the way", () => {
  const container = draw(buildFor(FIX_FILED));

  expect(findColour(container, "15")).toBe("var(--error)");
  expect(findColour(container, "14")).toBe("var(--role-2)");
  expect(findColour(container, "16")).toBe("var(--fg-faint)");
  expect(
    draw(buildFor([FIX_FILED[0] as TaskState])).querySelector(".orbital-reach"),
  ).toHaveProperty("style.stroke", "var(--ok)");
});

test("a fix's spoke is noted `fix`, and its arc runs dashed from 7's spoke to its own", () => {
  const container = draw(buildFor(FIX_FILED));
  const arc = container.querySelector(".orbital-arc");

  expect(findSpoke(container, "14").querySelector(".orbital-note")?.textContent).toBe("fix");
  expect(findSpoke(container, "7").querySelector(".orbital-note")).toBeNull();
  expect(arc?.getAttribute("data-from")).toBe("7");
  expect(arc?.getAttribute("data-to")).toBe("14");
  expect(arc?.getAttribute("marker-end")).toBe("url(#orbital-arrow)");
});

test("labels run right of the top, left of it, and centred at the top and bottom", () => {
  const container = draw(buildFor(FIX_FILED));
  const anchor = (id: string) =>
    findSpoke(container, id).querySelector(".orbital-label")?.getAttribute("text-anchor");

  expect(anchor("7")).toBe("middle");
  expect(anchor("14")).toBe("start");
  expect(anchor("15")).toBe("middle");
  expect(anchor("16")).toBe("end");
});

const FIXES_FOLDED: TaskState[] = [
  { id: "7", status: "running", task: { prompt: "token bucket" } },
  ...Array.from(
    { length: 13 },
    (_, at): TaskState => ({
      id: String(30 + at),
      status: "completed",
      task: { prompt: "landed" },
    }),
  ),
  {
    id: "9",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    findings: [
      { id: "F1", lens: "security", title: "Clock", task: "20" },
      { id: "F2", lens: "security", title: "Skew", task: "21" },
    ],
    task: { prompt: "Review", role: "security-reviewer" },
  },
  { id: "20", status: "completed", task: { prompt: "clock" } },
  { id: "21", status: "completed", task: { prompt: "skew" } },
];

test("two fixes from 7 folded into the landed spoke each draw their own arc", () => {
  const warned = vi.spyOn(console, "error");
  const arcs = [...draw(buildFor(FIXES_FOLDED)).querySelectorAll(".orbital-arc")];

  expect(arcs.map((arc) => arc.getAttribute("data-fix"))).toEqual(["20", "21"]);
  expect(arcs.map((arc) => arc.getAttribute("data-to"))).toEqual(["landed", "landed"]);
  expect(warned).not.toHaveBeenCalled();
});

const LONG = "x".repeat(300);

test("a long title shows an ellipsised label, its tooltip holding the whole", () => {
  const spoke = findSpoke(
    draw(buildFor([{ id: "7", status: "running", task: { prompt: LONG } }])),
    "7",
  );
  const label = spoke.querySelector(".orbital-label")?.textContent ?? "";

  expect(label.endsWith("…")).toBe(true);
  expect(label.length).toBeLessThan(300);
  expect(spoke.querySelector("title")?.textContent).toBe(`#7 ${LONG}`);
});

test("a running agent is a dot labelled with the agent", () => {
  const container = draw(buildFor(FIX_FILED, new Map([["agent-5", "14"]])));
  const agent = container.querySelector('.orbital-agent[data-agent="agent-5"]') as Element;

  expect(agent.querySelector(".orbital-agent-label")?.textContent).toBe("agent-5");
  expect((agent.querySelector("circle") as SVGElement).style.fill).toBe("var(--role-2)");
});

test("the chosen spoke is marked, and a click on a spoke selects its item", () => {
  const onTask = vi.fn();
  const container = draw(buildFor(FIX_FILED), "14", onTask);

  fireEvent.click(findSpoke(container, "15"));

  expect(findSpoke(container, "14").getAttribute("aria-current")).toBe("true");
  expect(findSpoke(container, "15").getAttribute("aria-current")).toBeNull();
  expect(onTask).toHaveBeenCalledWith("15");
});

test("the legend says what each mark is, the rings' colours and the dashed arc", () => {
  const legend = draw(buildFor(FIX_FILED)).querySelector(".orbital-legend") as Element;

  expect(legend.textContent).toContain(ORBITAL_LEGEND);
  expect(legend.textContent).toContain("VerifyLenses");
  expect(legend.textContent).toContain(ARC_LEGEND);
});

test("the drawing redraws to the area's size, its outer ring the fitted one and never smaller than its least", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const container = draw(buildFor(FIX_FILED));
  const svg = () => container.querySelector("svg") as SVGSVGElement;
  const outer = () => container.querySelectorAll(".orbital-ring")[4]?.getAttribute("r");
  const observer = FakeResizeObserver.last as FakeResizeObserver;
  const fitted = layOrbitalArea(
    { width: 1384, height: 844 },
    buildFor(FIX_FILED).spokes,
    findLegendBox(844, ORBITAL_RINGS.length),
  );

  observer.resize({ width: 1384, height: 844 });
  expect(svg().getAttribute("viewBox")).toBe("0 0 1384 844");
  expect(outer()).toBe(String(OUTER_RADIUS * fitted.unit));
  observer.resize({ width: 200, height: 200 });
  expect(outer()).toBe(String(0.9 * 80));
  vi.unstubAllGlobals();
});

function readPoint(spoke: Element, selector: string): { x: string; y: string } | null {
  const text = spoke.querySelector(selector);
  return text === null
    ? null
    : { x: String(text.getAttribute("x")), y: String(text.getAttribute("y")) };
}

test("each spoke's label and note are drawn where the view places them", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const orbital = buildFor(FIX_FILED);
  const container = draw(orbital);
  const scale = layOrbitalArea(
    { width: 1384, height: 844 },
    orbital.spokes,
    findLegendBox(844, ORBITAL_RINGS.length),
  );

  (FakeResizeObserver.last as FakeResizeObserver).resize({ width: 1384, height: 844 });
  for (const spoke of orbital.spokes) {
    const place = placeSpokeLabel(spoke, scale);
    const drawn = findSpoke(container, spoke.id);
    expect(readPoint(drawn, ".orbital-label")).toEqual({ x: String(place.x), y: String(place.y) });
    expect(readPoint(drawn, ".orbital-note")).toEqual(
      place.noteY === null ? null : { x: String(place.x), y: String(place.noteY) },
    );
  }
  vi.unstubAllGlobals();
});

test("choosing another spoke keeps the layout, and a resize lays it out again", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const orbital = buildFor(FIX_FILED);
  const drawing = (chosen: string | null) => (
    <OrbitalDrawing orbital={orbital} chosen={chosen} onTask={() => undefined} />
  );
  const { rerender } = render(drawing(null));
  const laid = vi.mocked(layOrbitalArea);
  laid.mockClear();

  rerender(drawing("14"));
  rerender(drawing("15"));
  expect(laid).not.toHaveBeenCalled();
  (FakeResizeObserver.last as FakeResizeObserver).resize({ width: 1384, height: 844 });
  expect(laid).toHaveBeenCalledTimes(1);
  expect(laid).toHaveBeenLastCalledWith(
    { width: 1384, height: 844 },
    orbital.spokes,
    findLegendBox(844, ORBITAL_RINGS.length),
  );
  vi.unstubAllGlobals();
});

const NOW = Date.UTC(2026, 11, 10, 12);

function writeAgo(minutes: number): string {
  return new Date(NOW - minutes * 60_000).toISOString();
}

test("in Live, a recently landed spoke is faded, a running one at full strength", () => {
  const tasks: TaskState[] = [
    { id: "1", status: "completed", task: { prompt: "Landed" }, ended_at: writeAgo(15) },
    { id: "2", status: "running", task: { prompt: "Running" }, started_at: writeAgo(5) },
  ];
  const orbital = buildOrbital(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    "live",
    NOW,
  );
  const container = draw(orbital);

  expect(Number(findSpoke(container, "1").getAttribute("opacity"))).toBeLessThan(1);
  expect(Number(findSpoke(container, "2").getAttribute("opacity"))).toBe(1);
});

test("in Live, a recently landed spoke draws its passed rings' dots at its stations along its line", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const tasks: TaskState[] = [
    {
      id: "1",
      status: "completed",
      task: { prompt: "Landed" },
      started_at: writeAgo(25),
      ended_at: writeAgo(20),
    },
  ];
  const orbital = buildOrbital(
    selectFlowTasks(tasks, "all", NOTHING_HELD),
    NOTHING_HELD,
    "live",
    NOW,
  );
  const spoke = orbital.spokes[0] as OrbitalSpoke;
  const container = draw(orbital);
  const scale = layOrbitalArea(
    { width: 1384, height: 844 },
    orbital.spokes,
    findLegendBox(844, ORBITAL_RINGS.length),
  );

  (FakeResizeObserver.last as FakeResizeObserver).resize({ width: 1384, height: 844 });
  const dots = [...findSpoke(container, "1").querySelectorAll(".orbital-pass")];
  const node = findSpoke(container, "1").querySelector(".orbital-node");
  expect(spoke.radius).toBeLessThan(0.7);
  expect(
    dots.map((dot) => [
      dot.getAttribute("data-ring"),
      dot.getAttribute("cx"),
      dot.getAttribute("cy"),
    ]),
  ).toEqual(
    listPasses(spoke).map(({ ring, at }) => {
      const turn = (at.angle * Math.PI) / 180;
      return [
        ring,
        String(scale.cx + Math.sin(turn) * at.radius * scale.unit),
        String(scale.cy - Math.cos(turn) * at.radius * scale.unit),
      ];
    }),
  );
  expect(dots.at(-1)?.getAttribute("cx")).toBe(node?.getAttribute("cx"));
  expect(dots.at(-1)?.getAttribute("cy")).toBe(node?.getAttribute("cy"));
  vi.unstubAllGlobals();
});

function buildWithScenario(status: string): Orbital {
  const context = {
    ...NOTHING_HELD,
    scenarios: buildScenarioIndex([makeScenario(3, status, ["7"], { title: "Refunds settle" })]),
  };
  const tasks: TaskState[] = [
    ...FIX_FILED.slice(2),
    { id: "7", status: "completed", task: { prompt: "Landed" } },
  ];
  return buildOrbital(selectFlowTasks(tasks, "all", context), context);
}

test("while scenarios exist, a Scenarios ring in its own colour sits outside Merge pass", () => {
  const container = draw(buildWithScenario("waiting"));
  const rings = [...container.querySelectorAll(".orbital-rings > g")] as SVGElement[];
  const radius = (at: number) =>
    Number(rings[at]?.querySelector(".orbital-ring")?.getAttribute("r"));

  expect(
    [...container.querySelectorAll(".orbital-ring-label")].map((ring) => ring.textContent),
  ).toEqual(["Code", "Verify", "Lenses", "Prove", "Merge pass", "Scenarios"]);
  expect(radius(5)).toBeGreaterThan(radius(4));
  expect(rings[5]?.style.stroke).toBe("var(--role-6)");
  expect(new Set(rings.map((ring) => ring.style.stroke)).size).toBe(6);
  expect(container.querySelector(".orbital-legend")?.textContent).toContain("Merge passScenarios");
});

test("a spoke whose scenario waits reaches the Scenarios ring, passing a dot on each ring", () => {
  const container = draw(buildWithScenario("waiting"));
  const spoke = findSpoke(container, "7");

  expect(
    [...spoke.querySelectorAll(".orbital-pass")].map((dot) => dot.getAttribute("data-ring")),
  ).toEqual(["code", "verify", "lenses", "prove", "merge", "scenarios"]);
  expect(spoke.getAttribute("data-outcome")).toBe("open");
  expect(findColour(container, "7")).toBe("var(--role-6)");
  expect(container.textContent).not.toContain("Refunds settle");
});

test("a spoke whose scenario fails is marked failed at the Scenarios ring", () => {
  const container = draw(buildWithScenario("failing"));

  expect(findSpoke(container, "7").getAttribute("data-outcome")).toBe("failed");
  expect(findColour(container, "7")).toBe("var(--error)");
});

function drawAtScreenSize(orbital: Orbital): HTMLElement {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const container = draw(orbital);
  (FakeResizeObserver.last as FakeResizeObserver).resize({ width: 1384, height: 844 });
  vi.unstubAllGlobals();
  return container;
}

function readLegendY(container: HTMLElement, selector: string): number {
  return Number(container.querySelector(selector)?.getAttribute("y"));
}

test("with a Scenarios ring, the legend rises a row and its arc line stays inside the height", () => {
  const container = drawAtScreenSize(buildWithScenario("waiting"));

  expect(readLegendY(container, ".orbital-legend-head")).toBe(placeLegend(844, 6));
  expect(readLegendY(container, ".orbital-legend-arc")).toBeLessThanOrEqual(844);
});

test("with a Scenarios ring, the layout keeps clear of the six-ring legend's box", () => {
  const orbital = buildWithScenario("waiting");
  const laid = vi.mocked(layOrbitalArea);
  drawAtScreenSize(orbital);

  expect(laid).toHaveBeenLastCalledWith(
    { width: 1384, height: 844 },
    orbital.spokes,
    findLegendBox(844, 6),
  );
});

test("without scenarios, the legend and the layout's box are the five-ring ones", () => {
  const orbital = buildFor(FIX_FILED);
  const laid = vi.mocked(layOrbitalArea);
  const container = drawAtScreenSize(orbital);

  expect(readLegendY(container, ".orbital-legend-head")).toBe(placeLegend(844, 5));
  expect(laid).toHaveBeenLastCalledWith(
    { width: 1384, height: 844 },
    orbital.spokes,
    findLegendBox(844, 5),
  );
});

test("the legend's place and box need the ring count", () => {
  // @ts-expect-error the ring count has no default
  expect(() => placeLegend(844)).not.toThrow();
  // @ts-expect-error the ring count has no default
  expect(() => findLegendBox(844)).not.toThrow();
});

test("without scenarios no Scenarios ring is drawn", () => {
  const container = draw(buildFor(FIX_FILED));

  expect(container.querySelectorAll(".orbital-ring")).toHaveLength(5);
  expect(container.querySelector(".orbital-legend")?.textContent).not.toContain("Scenarios");
});
