/** Where the app is: the workspace it's on and the session it views. */

import type { Snapshot } from "../protocol";
import {
  attachActive,
  isAwaiting,
  isSamePlace,
  losePlace,
  NOWHERE,
  placeAttaching,
  placeStarting,
  refusePlace,
  servePlace,
  viewedName,
  viewPlace,
} from "./place";

const ATTACH = { type: "attach" as const, workspace: "w2", session: "s2" };

function makeSnapshot(id: string, name: string): Snapshot {
  return { session: { id, name } } as Snapshot;
}

const SERVED = [
  { id: "w1", sessions: [{ id: "s1", name: "one" }] },
  { id: "w2", sessions: [{ id: "s2", name: "renamed" }] },
];

test("a snapshot answering the Attach sent puts the app on its workspace and session", () => {
  const place = viewPlace(placeAttaching(NOWHERE, ATTACH), makeSnapshot("s2", "two"), null);

  expect(place).toEqual({
    workspace: "w2",
    session: "s2",
    sessionName: "two",
    attaching: null,
    starting: null,
  });
});

test("a snapshot's envelope's workspace comes before the Attach's", () => {
  const place = viewPlace(placeAttaching(NOWHERE, ATTACH), makeSnapshot("s2", "two"), "w9");

  expect(place.workspace).toBe("w9");
});

test("a snapshot with nothing sent keeps the workspace the app is on", () => {
  const on = { ...NOWHERE, workspace: "w1", session: "s1" };

  expect(viewPlace(on, makeSnapshot("s3", "three"), null).workspace).toBe("w1");
});

test("a refused Attach leaves the app where it was", () => {
  expect(refusePlace(placeAttaching(NOWHERE, ATTACH))).toEqual(NOWHERE);
});

test("a snapshot answering the NewSession sent puts the app on its workspace, awaiting nothing", () => {
  const place = viewPlace(placeStarting(NOWHERE, "w2"), makeSnapshot("s9", "new"), null);

  expect(place).toMatchObject({ workspace: "w2", session: "s9", starting: null });
});

test("a refused NewSession leaves the app where it was, awaiting nothing", () => {
  expect(refusePlace(placeStarting(NOWHERE, "w2"))).toEqual(NOWHERE);
});

test("a lost link stops awaiting the NewSession sent, keeping the rest of the place", () => {
  const place = { ...placeAttaching(NOWHERE, ATTACH), workspace: "w1", session: "s1" };

  expect(losePlace(placeStarting(place, "w2"))).toEqual(place);
});

test("the app awaits while an Attach or a NewSession it sent is unanswered", () => {
  expect(isAwaiting(NOWHERE)).toBe(false);
  expect(isAwaiting(placeAttaching(NOWHERE, ATTACH))).toBe(true);
  expect(isAwaiting(placeStarting(NOWHERE, "w2"))).toBe(true);
});

test("the app leaves the workspace it's on once the catalog doesn't list it", () => {
  const on = {
    workspace: "w3",
    session: "s3",
    sessionName: "three",
    attaching: ATTACH,
    starting: "w2",
  };

  expect(servePlace(on, SERVED)).toEqual({ ...NOWHERE, attaching: ATTACH, starting: "w2" });
  expect(servePlace({ ...on, workspace: "w1" }, SERVED).workspace).toBe("w1");
  expect(servePlace(NOWHERE, SERVED)).toBe(NOWHERE);
});

test("the app keeps its place once the catalog lists its workspace", () => {
  const on = { ...NOWHERE, workspace: "w1", session: "s1", sessionName: "one" };

  expect(servePlace(on, SERVED)).toBe(on);
});

test("the app keeps its place once the catalog lists its workspace twice", () => {
  const on = { ...NOWHERE, workspace: "w1", session: "s1", sessionName: "one" };

  expect(servePlace(on, [...SERVED, { id: "w1", sessions: [] }])).toBe(on);
});

test("the app on no workspace stays there whatever the catalog lists", () => {
  const nowhere = { ...NOWHERE, attaching: ATTACH, starting: "w2" };

  expect(servePlace(nowhere, SERVED)).toBe(nowhere);
});

test("the session viewed is named as the catalog names it, else as its snapshot did", () => {
  const on = { ...NOWHERE, workspace: "w2", session: "s2", sessionName: "two" };

  expect(viewedName(on, SERVED)).toBe("renamed");
  expect(viewedName(on, [])).toBe("two");
});

test("attaching to a workspace's active session names it; none without one", () => {
  const sessions = [{ id: "s1" }, { id: "s2", active: true }];

  expect(attachActive({ id: "w1", sessions })).toEqual({
    type: "attach",
    workspace: "w1",
    session: "s2",
  });
  expect(attachActive({ id: "w1", sessions: [{ id: "s1", active: false }] })).toBeNull();
});

test("places are the same when they view the same session on the same workspace", () => {
  const on = { ...NOWHERE, workspace: "w1", session: "s1" };

  expect(isSamePlace(on, { ...on, sessionName: "renamed", starting: "w2" })).toBe(true);
  expect(isSamePlace(on, { ...on, session: "s2" })).toBe(false);
  expect(isSamePlace(on, { ...on, workspace: "w2" })).toBe(false);
});
