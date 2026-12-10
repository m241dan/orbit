/** The Flow view's tool row: the switch between Live and Session. */

import { fireEvent, render, screen, within } from "@testing-library/react";
import type { FlowWindow } from "../../state/flow";
import { FakeMedia } from "../../testing/fakes";
import { makeFakeThree } from "../../testing/three";
import { selectFlowTasks } from "../../view/flow/filters";
import { buildMetro } from "../../view/flow/metro";
import { type FlowActions, FlowView } from "./FlowView";

const NOTHING_HELD = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

/** The Flow view, on Metro with no tasks, in `window`, telling `onWindow` of a click. */
function show(window: FlowWindow, onWindow: (window: FlowWindow) => void = () => {}): void {
  const actions: FlowActions = {
    onTab: () => {},
    onFilter: () => {},
    onTask: () => {},
    onSelect: () => {},
    onDimension: () => {},
    onWindow,
    onLost: () => {},
  };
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
