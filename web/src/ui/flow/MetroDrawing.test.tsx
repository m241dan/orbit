import { fireEvent, render } from "@testing-library/react";
import type { TaskState } from "../../protocol";
import { makeScenario, NOTHING_HELD } from "../../testing/flow";
import { FakeResizeObserver } from "../../testing/resize";
import { selectFlowTasks } from "../../view/flow/filters";
import { buildMetro, METRO_STATIONS, type Metro } from "../../view/flow/metro";
import { LANDED_SPOKE } from "../../view/flow/orbital";
import { buildScenarioIndex } from "../../view/flow/scenarioGate";
import type { FlowStation } from "../../view/flow/stages";
import { MetroDrawing } from "./MetroDrawing";

function map(tasks: readonly TaskState[], waiting: readonly string[] = []): Metro {
  const context = { ...NOTHING_HELD, waitingToMerge: waiting };
  return buildMetro(selectFlowTasks(tasks, "all", context), context);
}

function draw(metro: Metro, chosen: string | null = null, onTask = (_id: string) => undefined) {
  return render(<MetroDrawing metro={metro} chosen={chosen} onTask={onTask} />).container;
}

function findLine(container: HTMLElement, id: string): Element {
  return container.querySelector(`.metro-line[data-task="${id}"]`) as Element;
}

const LONG = "x".repeat(300);

test("a 300-character title shows an ellipsised label, its tooltip holding the whole title", () => {
  const container = draw(map([{ id: "7", status: "running", task: { prompt: LONG } }]));
  const line = findLine(container, "7");
  const label = line.querySelector(".metro-label")?.textContent ?? "";

  expect(label.endsWith("…")).toBe(true);
  expect(label.length).toBeLessThan(300);
  expect(line.querySelector("title")?.textContent).toBe(`#7 ${LONG}`);
});

test("a short title shows whole", () => {
  const container = draw(map([{ id: "7", status: "running", task: { prompt: "token bucket" } }]));

  expect(findLine(container, "7").querySelector(".metro-label")?.textContent).toBe(
    "#7 token bucket",
  );
});

test("the station heads read Draft to Done", () => {
  const container = draw(map([]));

  expect([...container.querySelectorAll(".metro-head")].map((head) => head.textContent)).toEqual([
    "Draft",
    "Code",
    "Checks",
    "Land",
    "Lenses",
    "Prove",
    "Merge pass",
    "Done",
  ]);
});

const ALL_REACHES: TaskState[] = [
  { id: "1", status: "completed", task: { prompt: "Landed" } },
  { id: "2", status: "running", task: { prompt: "Coding" } },
  { id: "3", status: "error", reason: "unit tests failed", task: { prompt: "Broke" } },
  { id: "4", status: "completed", task: { prompt: "Waiting" } },
  { id: "5", status: "running", fixes: "3", task: { prompt: "Fix" } },
];

test("each line's reached node shows how it got there, a failure's reason under it", () => {
  const container = draw(map(ALL_REACHES, ["4"]));
  const reached = (id: string) => findLine(container, id).querySelector(".metro-reached");

  expect(reached("1")?.getAttribute("class")).toBe("metro-reached passed");
  expect(reached("2")?.getAttribute("class")).toBe("metro-reached here");
  expect(reached("3")?.getAttribute("class")).toBe("metro-reached failed");
  expect(reached("3")?.textContent).toBe("!");
  expect(reached("4")?.getAttribute("class")).toBe("metro-reached held");
  expect(findLine(container, "3").textContent).toContain("unit tests failed");
});

test("a draft's reached node is hollow, ringed in its line's colour", () => {
  const container = draw(map([{ id: "6", status: "draft", task: { prompt: "Drafted" } }]));
  const line = findLine(container, "6");
  const reached = line.querySelector(".metro-reached") as SVGElement;
  const track = line.querySelector(".metro-track") as SVGElement;

  expect(reached.getAttribute("class")).toBe("metro-reached drafted");
  expect(reached.style.stroke).toBe(track.style.stroke);
});

test("failures draw in the error colour, held lines in the warning's, others in their hue", () => {
  const container = draw(map(ALL_REACHES, ["4"]));
  const stroke = (id: string) =>
    (findLine(container, id).querySelector(".metro-track") as SVGElement).style.stroke;

  expect(stroke("3")).toBe("var(--error)");
  expect(stroke("4")).toBe("var(--warn)");
  expect(stroke("2")).toMatch(/^var\(--role-[1-6]\)$/);
});

test("a fix of checks branches dashed from its fixed task, carrying its label", () => {
  const container = draw(map(ALL_REACHES));

  expect(container.querySelectorAll(".metro-branch")).toHaveLength(1);
  expect(findLine(container, "5").querySelector(".metro-note.branch")?.textContent).toBe(
    "fix of checks",
  );
});

test("a reviewed line carries its lens letters and findings, and the chips show", () => {
  const container = draw(
    map([
      { id: "7", status: "completed", task: { prompt: "Bucket" } },
      {
        id: "8",
        status: "running",
        queued_as: "review",
        reviewed: ["7"],
        task: { prompt: "Review", role: "bugs-reviewer" },
        findings: [{ id: "F1", lens: "bugs", title: "Off by one" }],
      },
    ]),
  );

  expect(findLine(container, "7").textContent).toContain("B");
  expect(findLine(container, "7").textContent).toContain("1 finding → 0 fixes");
  expect([...container.querySelectorAll(".metro-chip")].map((chip) => chip.textContent)).toEqual([
    "checks free",
    "1 review running",
  ]);
});

test("the chosen line is emphasised, and a click on a line selects its task", () => {
  const chosen: string[] = [];
  const container = draw(map(ALL_REACHES), "2", (id) => {
    chosen.push(id);
  });

  fireEvent.click(findLine(container, "3"));

  expect(findLine(container, "2").getAttribute("class")).toBe("metro-line chosen");
  expect(findLine(container, "2").getAttribute("aria-current")).toBe("true");
  expect(chosen).toEqual(["3"]);
});

test("the map redraws to the area's size when it's resized, and stops watching once gone", () => {
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  const { container, unmount } = render(
    <MetroDrawing metro={map(ALL_REACHES)} chosen={null} onTask={() => undefined} />,
  );
  const svg = () => container.querySelector("svg") as SVGSVGElement;
  const observer = FakeResizeObserver.last as FakeResizeObserver;

  expect(svg().getAttribute("width")).toBe("960");
  observer.resize({ width: 1384, height: 844 });
  expect(svg().getAttribute("viewBox")).toBe("0 0 1384 844");
  observer.resize({ width: 0, height: 0 });
  expect(svg().getAttribute("width")).toBe("960");
  observer.resize({ width: 1200, height: 700 });
  observer.resize(null);
  expect(svg().getAttribute("width")).toBe("960");
  expect(observer.observed).toBe(true);
  unmount();
  expect(observer.observed).toBe(false);
  vi.unstubAllGlobals();
});

test("many lines grow the map taller than its area", () => {
  const tasks: TaskState[] = Array.from({ length: 20 }, (_, n) => ({
    id: `${n}`,
    status: "running",
    task: { prompt: `Task ${n}` },
  }));
  const container = draw(map(tasks));

  expect(Number(container.querySelector("svg")?.getAttribute("height"))).toBeGreaterThan(540);
});

function findStationX(container: HTMLElement, station: FlowStation): string {
  const column = METRO_STATIONS.findIndex((each) => each.station === station);
  return container.querySelectorAll(".metro-head")[column]?.getAttribute("x") ?? "";
}

function findNodeStroke(line: Element, x: string): string {
  return (line.querySelector(`.metro-node[cx="${x}"]`) as SVGElement).style.stroke;
}

test("a running line is solid up to Code and dotted from there to Done", () => {
  const container = draw(map([{ id: "1", status: "running", task: { prompt: "Coding" } }]));
  const line = findLine(container, "1");
  const track = line.querySelector(".metro-track") as Element;
  const ahead = line.querySelector(".metro-ahead") as Element;
  const reached = line.querySelector(".metro-reached circle") as Element;

  expect(track.getAttribute("x2")).toBe(findStationX(container, "code"));
  expect(track.getAttribute("x2")).toBe(ahead.getAttribute("x1"));
  expect(track.getAttribute("x2")).toBe(reached.getAttribute("cx"));
  expect(ahead.getAttribute("x2")).toBe(findStationX(container, "done"));
});

test("a running line's passed node takes its colour and the nodes ahead the border's", () => {
  const container = draw(map([{ id: "1", status: "running", task: { prompt: "Coding" } }]));
  const line = findLine(container, "1");
  const colour = (line.querySelector(".metro-track") as SVGElement).style.stroke;

  expect(findNodeStroke(line, findStationX(container, "draft"))).toBe(colour);
  expect(findNodeStroke(line, findStationX(container, "checks"))).toBe("var(--border-strong)");
});

test("a fix line starts at Code: no node at Draft, its track from Code", () => {
  const container = draw(map(ALL_REACHES));
  const line = findLine(container, "5");
  const draft = findStationX(container, "draft");

  expect(line.querySelector(`.metro-node[cx="${draft}"]`)).toBeNull();
  expect(line.querySelector(".metro-track")?.getAttribute("x1")).toBe(
    findStationX(container, "code"),
  );
});

test("a queued fix shows its reached node at Code, its labels ending left of it", () => {
  const container = draw(
    map([
      { id: "3", status: "error", task: { prompt: "Broke" } },
      { id: "5", status: "pending", fixes: "3", task: { prompt: "Fix" } },
    ]),
  );
  const line = findLine(container, "5");
  const code = Number(findStationX(container, "code"));

  expect(line.querySelector(".metro-reached circle")?.getAttribute("cx")).toBe(`${code}`);
  for (const label of line.querySelectorAll(".metro-label, .metro-note.branch")) {
    expect(label.getAttribute("text-anchor")).toBe("end");
    expect(Number(label.getAttribute("x"))).toBe(code - 24);
  }
});

test("a line that isn't a fix keeps its node at Draft and its label over it", () => {
  const container = draw(map(ALL_REACHES));
  const line = findLine(container, "2");
  const draft = findStationX(container, "draft");

  expect(line.querySelector(`.metro-node[cx="${draft}"]`)).not.toBeNull();
  expect(line.querySelector(".metro-track")?.getAttribute("x1")).toBe(draft);
  expect(line.querySelector(".metro-label")?.getAttribute("x")).toBe(`${Number(draft) - 10}`);
});

test("a branch ends at its fix line's Code node, the merge note starting right of Merge pass", () => {
  const container = draw(
    map([
      { id: "7", status: "completed", task: { prompt: "Bucket" } },
      {
        id: "21",
        status: "completed",
        queued_as: "review",
        reviewed: ["7"],
        task: { prompt: "Review", role: "bugs-reviewer" },
        findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "14" }],
      },
      { id: "14", status: "running", task: { prompt: "Fix" } },
    ]),
  );
  const path = container.querySelector(".metro-branch")?.getAttribute("d") ?? "";
  const ring = findLine(container, "14").querySelector(".metro-reached .ring") as Element;
  const [x] = findNoteAt(container, "7", "1 finding → 1 fix").split(",");

  expect(path).toMatch(
    new RegExp(
      `Q${ring.getAttribute("cx")},[\\d.]+ ${ring.getAttribute("cx")},[\\d.]+ V${Number(ring.getAttribute("cy")) - 12}$`,
    ),
  );
  expect(Number(x)).toBe(Number(findStationX(container, "merge")) + 10);
});

test("the checks chip sits under Checks and the lens letters under Lenses", () => {
  const container = draw(
    map([
      { id: "7", status: "completed", task: { prompt: "Bucket" } },
      {
        id: "8",
        status: "running",
        queued_as: "review",
        reviewed: ["7"],
        task: { prompt: "Review", role: "bugs-reviewer" },
      },
    ]),
  );
  const chip = container.querySelector(".metro-chip text") as Element;
  const letters = [...findLine(container, "7").querySelectorAll(".metro-note")].find(
    (note) => note.textContent === "B",
  ) as Element;

  expect(chip.textContent).toBe("checks free");
  expect(chip.getAttribute("x")).toBe(findStationX(container, "checks"));
  expect(letters.getAttribute("x")).toBe(findStationX(container, "lenses"));
});

function findNoteAt(container: HTMLElement, id: string, text: string): string {
  const note = [...findLine(container, id).querySelectorAll(".metro-note")].find(
    (each) => each.textContent === text,
  ) as Element;
  return `${note.getAttribute("x")},${note.getAttribute("y")}`;
}

test("a line failed at Lenses draws its reason apart from the lens letters", () => {
  const container = draw(
    map([
      { id: "1", status: "completed", task: { prompt: "Landed" } },
      {
        id: "2",
        status: "error",
        reason: "agent crashed",
        queued_as: "review",
        reviewed: ["1"],
        task: { prompt: "Review", role: "bugs-reviewer" },
      },
    ]),
  );

  expect(findNoteAt(container, "1", "agent crashed")).not.toBe(findNoteAt(container, "1", "B"));
});

test("a line failed at Merge pass with findings draws its reason apart from the merge note", () => {
  const container = draw(
    map([
      { id: "1", status: "completed", task: { prompt: "Landed" } },
      {
        id: "2",
        status: "completed",
        queued_as: "review",
        reviewed: ["1"],
        task: { prompt: "Review", role: "fit-reviewer" },
        findings: [{ id: "F1", lens: "fit", title: "Wrong layer" }],
      },
      {
        id: "3",
        status: "error",
        reason: "rebase failed",
        origin: "merge-pass",
        queued_as: "review",
        reviewed: ["1"],
        task: { prompt: "Merge", role: "merger" },
      },
    ]),
  );

  expect(findNoteAt(container, "1", "rebase failed")).not.toBe(
    findNoteAt(container, "1", "1 finding → 0 fixes"),
  );
});

test("a line failed at Code draws its reason under Code, beside the other notes", () => {
  const container = draw(
    map([{ id: "1", status: "error", reason: "agent crashed", task: { prompt: "Broke" } }]),
  );
  const [x, y] = findNoteAt(container, "1", "agent crashed").split(",");
  const node = findLine(container, "1").querySelector(".metro-reached circle") as Element;

  expect(x).toBe(findStationX(container, "code"));
  expect(Number(y)).toBe(Number(node.getAttribute("cy")) + 26);
});

test("a packed map keeps a lower-tier reason clear of the next line's ring", () => {
  const fillers: TaskState[] = Array.from({ length: 20 }, (_, n) => ({
    id: `filler-${n}`,
    status: "running",
    task: { prompt: `Task ${n}` },
  }));
  const container = draw(
    map([
      { id: "1", status: "completed", task: { prompt: "Failed at Lenses" } },
      {
        id: "2",
        status: "error",
        reason: "agent crashed",
        queued_as: "review",
        reviewed: ["1"],
        task: { prompt: "Review", role: "bugs-reviewer" },
      },
      { id: "3", status: "completed", task: { prompt: "At Lenses" } },
      {
        id: "4",
        status: "running",
        queued_as: "review",
        reviewed: ["3"],
        task: { prompt: "Review", role: "bugs-reviewer" },
      },
      ...fillers,
    ]),
  );
  const reasonY = Number(findNoteAt(container, "1", "agent crashed").split(",")[1]);
  const ring = findLine(container, "3").querySelector(".metro-reached .ring") as Element;

  expect(reasonY + 4).toBeLessThan(Number(ring.getAttribute("cy")) - 12);
});

test("a map with room to spare keeps its lines at the widest gap", () => {
  const container = draw(
    map([
      { id: "1", status: "running", task: { prompt: "First" } },
      { id: "2", status: "running", task: { prompt: "Second" } },
    ]),
  );
  const nodeY = (id: string) =>
    Number(findLine(container, id).querySelector(".metro-reached circle")?.getAttribute("cy"));

  expect(nodeY("2") - nodeY("1")).toBe(84);
  expect(container.querySelector("svg")?.getAttribute("height")).toBe("540");
});

test("past the map's limit its note says how many earlier tasks are left out", () => {
  const many = Array.from({ length: 31 }, (_, n) => ({
    id: `${n + 1}`,
    status: "running" as const,
    task: { prompt: `Task ${n + 1}` },
  }));

  const container = draw(map(many));

  expect(container.querySelectorAll(".metro-line")).toHaveLength(30);
  expect(container.querySelector(".metro-left-out")?.textContent).toBe(
    `1 earlier task isn't shown; Metro keeps the latest 30.`,
  );
});

test("within the map's limit there's no note on tasks left out", () => {
  expect(
    draw(map([{ id: "7", status: "running", task: { prompt: "x" } }])).querySelector(
      ".metro-left-out",
    ),
  ).toBeNull();
});

const NOW = Date.UTC(2026, 11, 10, 12);

function writeAgo(minutes: number): string {
  return new Date(NOW - minutes * 60_000).toISOString();
}

const LIVE = buildMetro(
  selectFlowTasks(
    [
      { id: "1", status: "completed", task: { prompt: "Old" }, ended_at: writeAgo(50) },
      { id: "2", status: "completed", task: { prompt: "Recent" }, ended_at: writeAgo(10) },
      { id: "3", status: "running", task: { prompt: "Running" }, started_at: writeAgo(5) },
    ],
    "all",
    NOTHING_HELD,
  ),
  NOTHING_HELD,
  "live",
  NOW,
);

function findStub(container: HTMLElement): Element | null {
  return container.querySelector(`.metro-stub[data-task="${LANDED_SPOKE}"]`);
}

test("Live's stub row reads `1 landed earlier`, and a click on it selects the summary", () => {
  const chosen: string[] = [];
  const container = draw(LIVE, null, (id) => {
    chosen.push(id);
  });
  const stub = findStub(container) as Element;

  fireEvent.click(stub);

  expect(stub.querySelector(".metro-label")?.textContent).toBe("1 landed earlier");
  expect(stub.querySelector(".metro-track")).not.toBeNull();
  expect(chosen).toEqual([LANDED_SPOKE]);
});

test("the stub sits at the foot, below every line, and is emphasised while chosen", () => {
  const container = draw(LIVE, LANDED_SPOKE);
  const stub = findStub(container) as Element;
  const stubY = Number(stub.querySelector(".metro-track")?.getAttribute("y1"));
  const lineYs = ["2", "3"].map((id) =>
    Number(findLine(container, id).querySelector(".metro-track")?.getAttribute("y1")),
  );

  expect(stub.getAttribute("class")).toBe("metro-stub chosen");
  expect(stub.getAttribute("aria-current")).toBe("true");
  expect(Math.max(...lineYs)).toBeLessThan(stubY);
});

test("a recent line's group is faded in Live, a running line's at full strength", () => {
  const container = draw(LIVE);

  expect(Number(findLine(container, "2").getAttribute("opacity"))).toBeLessThan(1);
  expect(Number(findLine(container, "3").getAttribute("opacity"))).toBe(1);
});

test("Session's map draws no stub", () => {
  expect(findStub(draw(map(ALL_REACHES)))).toBeNull();
});

function mapWithScenarios(tasks: readonly TaskState[]): Metro {
  const context = {
    ...NOTHING_HELD,
    scenarios: buildScenarioIndex([makeScenario(3, "failing", ["1"], { title: "Refunds settle" })]),
  };
  return buildMetro(selectFlowTasks(tasks, "all", context), context);
}

test("while scenarios exist, a Scenarios head stands before Done and lines run to Done", () => {
  const container = draw(
    mapWithScenarios([{ id: "1", status: "completed", task: { prompt: "Landed" } }]),
  );
  const heads = [...container.querySelectorAll(".metro-head")];
  const line = findLine(container, "1");
  const reached = line.querySelector(".metro-reached circle") as Element;

  expect(heads.map((head) => head.textContent).slice(-3)).toEqual([
    "Merge pass",
    "Scenarios",
    "Done",
  ]);
  expect(reached.getAttribute("cx")).toBe(heads[7]?.getAttribute("x"));
  expect(line.querySelector(".metro-ahead")?.getAttribute("x2")).toBe(heads[8]?.getAttribute("x"));
  expect(line.querySelectorAll(".metro-node, .metro-reached")).toHaveLength(9);
  expect(line.textContent).toContain("scenario failing");
  expect(container.textContent).not.toContain("Refunds settle");
});
