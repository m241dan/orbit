/** The Flow view's tool row: the switch between Live and Session, and its 3D scenes' window. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { FlowDrawing, FlowWindow } from "../../state/flow";
import { FakeMedia } from "../../testing/fakes";
import { makeFakeThree, readCameraAngle, turnByDrag } from "../../testing/three";
import { selectFlowTasks } from "../../view/flow/filters";
import { VIEW_ANGLES } from "../../view/flow/framing";
import { buildMetro } from "../../view/flow/metro";
import { buildTrace } from "../../view/flow/trace";
import { type FlowActions, FlowView } from "./FlowView";

const NOTHING_HELD = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** The view's actions, telling `onWindow` of a window chosen and nothing else. */
function makeActions(onWindow: (window: FlowWindow) => void = () => {}): FlowActions {
  return {
    onTab: () => {},
    onFilter: () => {},
    onTask: () => {},
    onSelect: () => {},
    onDimension: () => {},
    onWindow,
    onLost: () => {},
  };
}

/** The Flow view, on Metro with no tasks, in `window`, telling `onWindow` of a click. */
function show(window: FlowWindow, onWindow: (window: FlowWindow) => void = () => {}): void {
  const actions = makeActions(onWindow);
  const metro = buildMetro(selectFlowTasks([], "all", NOTHING_HELD), NOTHING_HELD);
  render(
    <FlowView
      tab="metro"
      filter="all"
      window={window}
      drawing={{ tab: "metro", metro }}
      empty={true}
      chosen={null}
      selected={false}
      look="live"
      drawn={{
        dimension: "2d",
        webgl: "missing",
        scene: { ...makeFakeThree().three, media: new FakeMedia() },
        theme: "light",
      }}
      actions={actions}
    />,
  );
}

/** The button `name` of the Window switch. */
function findWindow(name: string): HTMLElement {
  return within(screen.getByRole("group", { name: "Window" })).getByRole("button", { name });
}

test("the Window switch shows Live pressed by default, after the Drawing switch", () => {
  show("live");

  const groups = screen.getAllByRole("group").map((group) => group.getAttribute("aria-label"));
  expect(groups.slice(-2)).toEqual(["Drawing", "Window"]);
  expect(findWindow("Live").getAttribute("aria-pressed")).toBe("true");
  expect(findWindow("Session").getAttribute("aria-pressed")).toBe("false");
});

test("a click on Session tells the action, with no key named in its tooltip", () => {
  const chosen: FlowWindow[] = [];
  show("live", (window) => chosen.push(window));

  fireEvent.click(findWindow("Session"));

  expect(chosen).toEqual(["session"]);
  expect(findWindow("Session").getAttribute("title")).toBeNull();
});

test("in Session, Session is the one pressed", () => {
  show("session");

  expect(findWindow("Session").getAttribute("aria-pressed")).toBe("true");
  expect(findWindow("Live").getAttribute("aria-pressed")).toBe("false");
});

/** No tasks, as Flow's filter keeps them. */
const NO_TASKS = selectFlowTasks([], "all", NOTHING_HELD);

/** Each 3D tab's drawing of no tasks, the same object whichever window shows it. */
const DRAWINGS: Readonly<Record<"metro" | "trace", FlowDrawing>> = {
  metro: { tab: "metro", metro: buildMetro(NO_TASKS, NOTHING_HELD) },
  trace: { tab: "trace", trace: buildTrace(NO_TASKS, NOTHING_HELD, 0) },
};

/**
 * Show `tab` in 3D in Session, turn its camera by a drag, then show the same drawing in Live, and
 * answer the angle its camera views from then.
 */
async function turnThenGoLive(tab: "metro" | "trace") {
  const fake = makeFakeThree();
  const view = (window: FlowWindow) => (
    <FlowView
      tab={tab}
      filter="all"
      window={window}
      drawing={DRAWINGS[tab]}
      empty={false}
      chosen={null}
      selected={false}
      look="live"
      drawn={{
        dimension: "3d",
        webgl: "available",
        scene: { ...fake.three, media: new FakeMedia() },
        theme: "light",
      }}
      actions={makeActions()}
    />
  );
  const { rerender } = render(view("session"));
  await act(async () => {
    await fake.three.load();
  });
  act(() => turnByDrag(fake.renderers[0]));
  expect(readCameraAngle(fake.renderers[0]).azimuth).not.toBeCloseTo(VIEW_ANGLES[tab].azimuth, 0);

  rerender(view("live"));

  return readCameraAngle(fake.renderers[0]);
}

test.each<"metro" | "trace">(["metro", "trace"])(
  "showing %s's 3D drawing in Live after a drag in Session fits its camera again",
  async (tab) => {
    const angle = await turnThenGoLive(tab);

    expect(angle).toEqual({
      azimuth: expect.closeTo(VIEW_ANGLES[tab].azimuth),
      elevation: expect.closeTo(VIEW_ANGLES[tab].elevation),
    });
  },
);
