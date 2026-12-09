/** Metro's drawing: labels cut to their space, each reach's node, branches, chips and resizing. */

import { act, fireEvent, render } from "@testing-library/react";
import type { TaskState } from "../../protocol";
import type { FlowContext } from "../../view/flow/filters";
import { buildMetro, type Metro } from "../../view/flow/metro";
import { MetroDrawing } from "./MetroDrawing";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** The map of `tasks` with nothing held but the work `waiting` to merge. */
function map(tasks: readonly TaskState[], waiting: readonly string[] = []): Metro {
  return buildMetro(tasks, "all", { ...NOTHING_HELD, waitingToMerge: waiting });
}

/** Metro's drawing of `metro`, task `chosen` marked, clicks told to `onTask`. */
function draw(metro: Metro, chosen: string | null = null, onTask = (_id: string) => undefined) {
  return render(<MetroDrawing metro={metro} chosen={chosen} onTask={onTask} />).container;
}

/** The line of task `id` in `container`. */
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

/** A stand-in `ResizeObserver` that keeps its callback, to call as the area is resized. */
class FakeResizeObserver {
  static last: FakeResizeObserver | null = null;
  readonly callback: ResizeObserverCallback;
  observed = false;

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    FakeResizeObserver.last = this;
  }

  observe(): void {
    this.observed = true;
  }

  disconnect(): void {
    this.observed = false;
  }

  /** Report the area resized to `width` by `height`, or no entry at all. */
  resize(rect: { width: number; height: number } | null): void {
    const entries = rect === null ? [] : [{ contentRect: rect }];
    act(() => this.callback(entries as unknown as ResizeObserverEntry[], this as never));
  }
}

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
