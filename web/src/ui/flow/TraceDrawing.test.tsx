import { fireEvent, render, screen } from "@testing-library/react";
import type { TaskState } from "../../protocol";
import { makeScenario, NOTHING_HELD } from "../../testing/flow";
import { type FlowContext, selectFlowTasks } from "../../view/flow/filters";
import { LANDED_SPOKE } from "../../view/flow/orbital";
import { buildScenarioIndex } from "../../view/flow/scenarioGate";
import { buildTrace, type Trace } from "../../view/flow/trace";
import { TraceDrawing } from "./TraceDrawing";

const T0 = Date.parse("2026-12-09T10:00:00Z");

function writeTime(minutes: number): string {
  return new Date(T0 + minutes * 60_000).toISOString();
}

const TASKS: TaskState[] = [
  {
    id: "7",
    status: "completed",
    commit: "8e41c2a99",
    started_at: writeTime(0),
    ended_at: writeTime(10),
    verify_started_at: writeTime(8),
    verify_ended_at: writeTime(10),
    task: { prompt: "token bucket" },
  },
  {
    id: "9",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    started_at: writeTime(11),
    ended_at: writeTime(15),
    task: { prompt: "Review", role: "security-reviewer" },
    findings: [{ id: "F1", lens: "security", title: "Leak", blocking: true, outcome: "filed" }],
  },
  { id: "8", status: "running", started_at: writeTime(12), task: { prompt: "wire limiter" } },
  { id: "3", status: "completed", task: { prompt: "earlier" } },
];

function buildSampleTrace(context: FlowContext = NOTHING_HELD, tasks = TASKS): Trace {
  return buildTrace(selectFlowTasks(tasks, "all", context), context, T0 + 30 * 60_000);
}

const COMPLETED_8 = TASKS.map((task) =>
  task.id === "8" ? { ...task, status: "completed" as const } : task,
);

function draw(trace: Trace, chosen: string | null = null, onTask = (_id: string) => undefined) {
  return render(<TraceDrawing trace={trace} chosen={chosen} onTask={onTask} />).container;
}

test("the gates show a row per landed task with its short commit and coloured cells", () => {
  const container = draw(buildSampleTrace());
  const row = container.querySelector('.trace-gates tr[data-task="7"]') as Element;

  expect(row.textContent).toContain("#7");
  expect(row.textContent).toContain("8e41c2a");
  expect(row.querySelector('[title="Security: blocking"]')?.getAttribute("data-look")).toBe(
    "blocking",
  );
  expect(
    [...container.querySelectorAll(".trace-gates thead th")].map((th) => th.textContent),
  ).toEqual(["", "", "Checks", "F", "B", "T", "L", "S", "P", "Prove", "Merge"]);
});

test("the Why card shows only while merges are held", () => {
  draw(buildSampleTrace());
  expect(screen.queryByRole("region", { name: "Why merges are held" })).toBeNull();

  draw(
    buildSampleTrace(
      {
        ...NOTHING_HELD,
        mergeHolds: [{ commit: "c", set: "stress", reason: "stress failed" }],
        waitingToMerge: ["8"],
      },
      COMPLETED_8,
    ),
  );
  expect(screen.getByRole("region", { name: "Why merges are held" }).textContent).toContain(
    "Merges are held by stress: stress failed. Waiting to merge: #8.",
  );
});

test("clicking task 7's bar selects task 7, and clicking a row selects its task", () => {
  const chosen: string[] = [];
  const container = draw(buildSampleTrace(), null, (id) => {
    chosen.push(id);
  });

  fireEvent.click(container.querySelector('.trace-bar[data-task="7"]') as Element);
  fireEvent.click(container.querySelector('.trace-label[data-task="9"]') as Element);

  expect(chosen).toEqual(["7", "9"]);
});

test("the waterfall labels each row, notes findings, and says what it leaves out", () => {
  const container = draw(buildSampleTrace());
  const labels = [...container.querySelectorAll(".trace-label b")].map((b) => b.textContent);

  expect(labels).toEqual([
    "#7 token bucket",
    "verify",
    "review of #7",
    "security-reviewer",
    "#8 wire limiter",
  ]);
  expect(container.querySelector('.trace-label b[title="#7 token bucket"]')).not.toBeNull();
  expect(container.textContent).toContain("F1 blocking");
  expect(container.textContent).toContain("1 earlier task has no times and isn't shown.");
});

test("a group's caret closes and opens its rows, without selecting its task", () => {
  const chosen: string[] = [];
  const container = draw(buildSampleTrace(), null, (id) => {
    chosen.push(id);
  });
  const caret = screen.getByRole("button", { name: "Close review of #7" });

  fireEvent.click(caret);
  expect(container.querySelector('.trace-label[data-task="9"]')).toBeNull();
  expect(caret.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "Open review of #7" }));
  expect(container.querySelector('.trace-label[data-task="9"]')).not.toBeNull();
  expect(chosen).toEqual([]);
});

test("the path's spans are outlined, the chosen task's rows marked, and each bar its tokens", () => {
  const container = draw(
    buildSampleTrace({ ...NOTHING_HELD, waitingToMerge: ["8"] }, COMPLETED_8),
    "7",
  );
  const bar = container.querySelector('.trace-bar[data-task="8"]') as Element;

  expect(bar.getAttribute("class")).toBe("trace-bar code path");
  expect(bar.getAttribute("data-tokens")).toBe("0");
  expect(bar.querySelector("title")?.textContent).toBe("#8 wire limiter · 0 tokens");
  expect(container.querySelector('.trace-label[data-task="7"]')?.getAttribute("aria-current")).toBe(
    "true",
  );
  expect(container.querySelector('.trace-bar[data-task="7"]')?.getAttribute("class")).toBe(
    "trace-bar code chosen",
  );
});

test("the bars span the area's width, the axis ending at now", () => {
  const container = draw(buildSampleTrace());
  const span = container.querySelector('.trace-bar[data-task="7"] .trace-span') as Element;

  expect(Number(span.getAttribute("x"))).toBe(8);
  expect(Number(span.getAttribute("width"))).toBeCloseTo((944 * 10) / 30);
  expect(container.querySelector(".trace-ticks")?.textContent).toContain("now");
  expect(container.querySelectorAll(".trace-ticks text")).toHaveLength(5);
});

test("the axis is a header row before the first label, its ticks within its height", () => {
  const container = draw(buildSampleTrace());
  const axis = container.querySelector(".trace-axis") as Element;
  const label = container.querySelector(".trace-label") as Element;
  const ticks = [...container.querySelectorAll(".trace-ticks text")];

  expect(axis.querySelector(".trace-ticks")).not.toBeNull();
  expect(axis.compareDocumentPosition(label) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(ticks).toHaveLength(5);
  expect(ticks.at(-1)?.textContent).toBe("now");
  expect(ticks.every((tick) => Number(tick.getAttribute("y")) <= 22)).toBe(true);
});

test("the bars' SVG is as tall as its rows, leaving the axis out", () => {
  const container = draw(buildSampleTrace());
  const rows = container.querySelectorAll(".trace-label").length;

  expect(container.querySelector(".trace-bars svg")?.getAttribute("height")).toBe(
    String(rows * 27),
  );
});

test("with no times at all there are no bars and no axis", () => {
  const container = draw(
    buildTrace(selectFlowTasks([TASKS[3] as TaskState], "all", NOTHING_HELD), NOTHING_HELD, T0),
  );

  expect(container.querySelectorAll(".trace-bar")).toHaveLength(0);
  expect(container.querySelector(".trace-ticks")).toBeNull();
});

test("with every task timed there's no note on tasks left out", () => {
  const container = draw(
    buildTrace(selectFlowTasks(TASKS.slice(0, 3), "all", NOTHING_HELD), NOTHING_HELD, T0),
  );

  expect(container.querySelector(".trace-untimed")).toBeNull();
  expect(container.querySelector(".trace-left-out")).toBeNull();
});

test("past the waterfall's limit its note says how many earlier tasks are left out", () => {
  const many = Array.from({ length: 31 }, (_, n) => ({
    id: String(n + 1),
    status: "completed" as const,
    started_at: writeTime(n),
    ended_at: writeTime(n + 1),
    task: { prompt: `task ${n + 1}` },
  }));
  const container = draw(
    buildTrace(selectFlowTasks(many, "all", NOTHING_HELD), NOTHING_HELD, T0 + 60 * 60_000),
  );

  expect(container.querySelector(".trace-left-out")?.textContent).toBe(
    `1 earlier task isn't shown; the waterfall keeps the latest 30.`,
  );
  expect(container.querySelector('.trace-label[data-task="1"]')).toBeNull();
});

const WINDOWED: TaskState[] = [
  {
    id: "1",
    status: "completed",
    commit: "1abcdef01",
    started_at: writeTime(0),
    ended_at: writeTime(10),
    task: { prompt: "old work" },
  },
  {
    id: "2",
    status: "completed",
    commit: "2abcdef01",
    started_at: writeTime(35),
    ended_at: writeTime(40),
    verify_started_at: writeTime(38),
    verify_ended_at: writeTime(40),
    task: { prompt: "recent work" },
  },
  { id: "3", status: "running", started_at: writeTime(45), task: { prompt: "live work" } },
];

function buildWindowed(window: "live" | "session" = "live"): Trace {
  return buildTrace(
    selectFlowTasks(WINDOWED, "all", NOTHING_HELD),
    NOTHING_HELD,
    T0 + 60 * 60_000,
    window,
  );
}

function showTrace(trace: Trace) {
  return <TraceDrawing trace={trace} chosen={null} onTask={() => undefined} />;
}

function listGateIds(container: Element): (string | null)[] {
  return [...container.querySelectorAll(".trace-gates tbody tr")].map((row) =>
    row.getAttribute("data-task"),
  );
}

test("a landed group starts collapsed, and clicking its caret opens it", () => {
  const container = draw(buildWindowed());

  expect(container.querySelector('.trace-label[data-task="2"].depth-1')).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open #2 recent work" }));
  expect(container.querySelector('.trace-label[data-task="2"].depth-1')?.textContent).toBe(
    "verify",
  );
  fireEvent.click(screen.getByRole("button", { name: "Close #2 recent work" }));
  expect(container.querySelector('.trace-label[data-task="2"].depth-1')).toBeNull();
});

test("in Live, Show all lists every landing and Show window the window's again", () => {
  const container = draw(buildWindowed());

  expect(listGateIds(container)).toEqual(["2"]);
  fireEvent.click(screen.getByRole("button", { name: "Show all" }));
  expect(listGateIds(container)).toEqual(["2", "1"]);
  fireEvent.click(screen.getByRole("button", { name: "Show window" }));
  expect(listGateIds(container)).toEqual(["2"]);
});

test("in Session the gates list every landing, with no Show all", () => {
  const container = draw(buildWindowed("session"));

  expect(listGateIds(container)).toEqual(["2", "1"]);
  expect(screen.queryByRole("button", { name: "Show all" })).toBeNull();
});

test("Show all resets when the window switches to Session and back to Live", () => {
  const { container, rerender } = render(showTrace(buildWindowed()));

  fireEvent.click(screen.getByRole("button", { name: "Show all" }));
  rerender(showTrace(buildWindowed("session")));
  rerender(showTrace(buildWindowed()));
  expect(listGateIds(container)).toEqual(["2"]);
  expect(screen.getByRole("button", { name: "Show all" })).toBeTruthy();
});

test("an opened caret stays open when the drawing redraws with a fresh trace", () => {
  const { container, rerender } = render(showTrace(buildWindowed()));

  fireEvent.click(screen.getByRole("button", { name: "Open #2 recent work" }));
  rerender(showTrace(buildWindowed()));
  expect(container.querySelector('.trace-label[data-task="2"].depth-1')?.textContent).toBe(
    "verify",
  );
});

test("the history row comes first, and a click on it selects the summary", () => {
  const chosen: string[] = [];
  const container = draw(buildWindowed(), LANDED_SPOKE, (id) => {
    chosen.push(id);
  });
  const first = container.querySelector(".trace-label") as Element;

  expect(first.textContent).toBe("1 landed earlier");
  expect(first.getAttribute("aria-current")).toBe("true");
  fireEvent.click(first);
  expect(chosen).toEqual([LANDED_SPOKE]);
});

test("the bars leave the history row's lane empty, the first bar on the row below", () => {
  const container = draw(buildWindowed());
  const rows = container.querySelectorAll(".trace-label").length;
  const lane = container.querySelector('.trace-bar[data-task="2"] .trace-lane') as Element;

  expect(container.querySelector(".trace-bars svg")?.getAttribute("height")).toBe(
    String(rows * 27),
  );
  expect(lane.getAttribute("y")).toBe("28");
});

test("while scenarios exist, the gates show a Scen. column whose cell's tooltip names each scenario", () => {
  const context = {
    ...NOTHING_HELD,
    scenarios: buildScenarioIndex([makeScenario(3, "failing", ["7"], { title: "Refunds settle" })]),
  };
  const container = draw(buildSampleTrace(context));
  const row = container.querySelector('.trace-gates tr[data-task="7"]') as Element;
  const cell = [...row.querySelectorAll(".trace-gate")].at(-1);

  expect(
    [...container.querySelectorAll(".trace-gates thead th")].map((th) => th.textContent).at(-1),
  ).toBe("Scen.");
  expect(cell?.getAttribute("title")).toBe("S3 failing: Refunds settle");
  expect(cell?.getAttribute("data-look")).toBe("failed");
  expect(container.textContent).not.toContain("Refunds settle");
});
