import { confirmRelease, confirmReset, findPrimaryChoice, noticeConfirm } from "./confirm";

test("the planner's reset says its role is read again", () => {
  expect(confirmReset("planner")).toEqual({
    title: "Reset the planner?",
    message:
      "The planner's conversation ends, and the next prompt starts a fresh one with its role read" +
      " again from .orbit/config.toml. Draft tasks stay.",
    yes: "reset",
    command: { type: "reset_conversation", agent: "planner" },
  });
});

test("another role's reset doesn't say its role is read again", () => {
  expect(confirmReset("architect").message).toBe(
    "The architect's conversation ends, and the next prompt starts a fresh one. Draft tasks stay.",
  );
});

test("the release names the sets that haven't passed and the findings not fixed", () => {
  const confirm = confirmRelease([
    { set: "stress", commit: "abc", reason: "Stress tests failed" },
    { set: "bugs-reviewer", commit: "abc", reason: "blocking finding", finding: "Fix it" },
    { set: "soak", commit: "def", reason: "Soak failed", finding: null },
  ]);

  expect(confirm).toEqual({
    title: "Release the merge hold?",
    message: "stress and soak haven't passed and the finding from bugs-reviewer isn't fixed.",
    yes: "release",
    command: { type: "release_hold" },
  });
});

test.each([
  [["stress"], [], "stress hasn't passed"],
  [[], ["a", "b", "c"], "the findings from a, b and c aren't fixed"],
  [[], [], ""],
])("the sets %j and lenses %j leave undone %j", (sets, lenses, words) => {
  const holds = [
    ...sets.map((set) => ({ set, commit: "abc", reason: "failed" })),
    ...lenses.map((set) => ({ set, commit: "abc", reason: "blocking finding", finding: "Fix" })),
  ];

  expect(confirmRelease(holds).message).toBe(`${words}.`);
});

test("a confirmation shows its keys, cancelling first", () => {
  expect(noticeConfirm(confirmReset("coder"))).toEqual({
    title: "Reset the coder?",
    message:
      "The coder's conversation ends, and the next prompt starts a fresh one. Draft tasks stay." +
      " (y reset · n/esc cancel)",
    choices: ["cancel", "reset"],
    primary: "reset",
  });
});

test("a notice's primary choice is the one it names", () => {
  expect(
    findPrimaryChoice({
      title: "t",
      message: "m",
      choices: ["cancel", "delete"],
      primary: "delete",
    }),
  ).toBe("delete");
});

test("a notice naming no primary choice has its first as primary", () => {
  expect(findPrimaryChoice({ title: "t", message: "m", choices: ["cancel", "delete"] })).toBe(
    "cancel",
  );
});

test("a notice with no choices has no primary choice", () => {
  expect(findPrimaryChoice({ title: "t", message: "m", choices: [] })).toBe("");
});
