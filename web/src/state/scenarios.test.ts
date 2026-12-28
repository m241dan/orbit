import type { ScenarioChanged } from "../protocol";
import { attachTo, receive, reduceAll } from "../testing/state";
import { type AppEvent, type AppState, canApproveScenarios, INITIAL_STATE } from "./app";

function buildScenario(id: number, approval = "draft"): ScenarioChanged {
  return {
    type: "scenario_changed",
    scenario_id: id,
    title: `Scenario ${id}`,
    sentence: `Given ${id}, then it holds.`,
    author: "planner",
    approval,
    status: "waiting",
    needs: [],
  };
}

function buildSnapshot(scenarios?: ScenarioChanged[]): AppEvent {
  return receive({ type: "snapshot", session: { id: "s1", name: "s1" }, scenarios });
}

function attachSession(scenarios?: ScenarioChanged[]): AppState {
  return reduceAll(INITIAL_STATE, ...attachTo(buildSnapshot(scenarios)));
}

function buildCatalog(active: boolean): AppEvent {
  const sessions = [{ id: "s1", name: "s1", active, state: "idle" }];
  return receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [{ id: "w1", label: "w1", sessions }],
    },
    { session: null, workspace: null },
  );
}

test("a Snapshot with two scenarios gives both, in order", () => {
  expect(attachSession([buildScenario(2), buildScenario(1)]).scenarios).toEqual([
    buildScenario(2),
    buildScenario(1),
  ]);
});

test("a Snapshot without scenarios gives none", () => {
  expect(attachSession().scenarios).toEqual([]);
});

test("a change to a known scenario replaces it in place", () => {
  const approved = buildScenario(1, "approved");

  const state = reduceAll(attachSession([buildScenario(1), buildScenario(2)]), receive(approved));

  expect(state.scenarios).toEqual([approved, buildScenario(2)]);
});

test("a change to a new scenario is appended", () => {
  const state = reduceAll(attachSession([buildScenario(1)]), receive(buildScenario(5)));

  expect(state.scenarios).toEqual([buildScenario(1), buildScenario(5)]);
});

test("another session's scenario change leaves the list as it is", () => {
  const attached = attachSession([buildScenario(1)]);

  expect(reduceAll(attached, receive(buildScenario(5), { session: "s2" }))).toBe(attached);
});

test("a later Snapshot replaces the list", () => {
  const followed = reduceAll(attachSession([buildScenario(1)]), receive(buildScenario(2)));

  expect(reduceAll(followed, buildSnapshot([buildScenario(9)])).scenarios).toEqual([
    buildScenario(9),
  ]);
});

test("scenarios can be approved only with the link up, viewing the active session", () => {
  const connected: AppEvent = {
    kind: "linkChanged",
    state: { kind: "connected", url: "wss://cp/" },
  };
  const reconnecting: AppEvent = {
    kind: "linkChanged",
    state: { kind: "reconnecting", url: "wss://cp/", since: 0 },
  };
  const active = reduceAll(
    INITIAL_STATE,
    connected,
    ...attachTo(buildSnapshot(), { catalog: buildCatalog(true) }),
  );
  const readOnly = reduceAll(
    INITIAL_STATE,
    connected,
    ...attachTo(buildSnapshot(), { catalog: buildCatalog(false) }),
  );

  expect(canApproveScenarios(INITIAL_STATE)).toBe(false);
  expect(canApproveScenarios(active)).toBe(true);
  expect(canApproveScenarios(readOnly)).toBe(false);
  expect(canApproveScenarios(reduceAll(active, reconnecting))).toBe(false);
});
