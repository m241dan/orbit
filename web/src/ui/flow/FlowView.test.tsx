import { fireEvent, render, screen, within } from "@testing-library/react";
import type { FlowWindow } from "../../state/flow";
import { selectFlowTasks } from "../../view/flow/filters";
import { buildMetro } from "../../view/flow/metro";
import { type FlowActions, FlowView } from "./FlowView";

const NOTHING_HELD = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

function makeActions(onWindow: (window: FlowWindow) => void = () => {}): FlowActions {
  return {
    onTab: () => {},
    onFilter: () => {},
    onTask: () => {},
    onSelect: () => {},
    onWindow,
  };
}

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
      actions={actions}
    />,
  );
}

function findWindow(name: string): HTMLElement {
  return within(screen.getByRole("group", { name: "Window" })).getByRole("button", { name });
}

test("the Window switch shows Live pressed by default, last in the tool row", () => {
  show("live");

  const groups = screen.getAllByRole("group").map((group) => group.getAttribute("aria-label"));
  expect(groups.slice(-1)).toEqual(["Window"]);
  expect(groups).not.toContain("Drawing");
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
