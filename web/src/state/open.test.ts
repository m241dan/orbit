import { changeOpen } from "./open";

type Box = { readonly kind: "closed" } | { readonly kind: "open"; readonly count: number };

function countUp(box: Box): Box {
  return changeOpen(box, (open) => ({ ...open, count: open.count + 1 }));
}

test("changing a closed box returns the same box", () => {
  const closed: Box = { kind: "closed" };

  expect(countUp(closed)).toBe(closed);
});

test("changing an open box returns the changed one", () => {
  expect(countUp({ kind: "open", count: 1 })).toEqual({ kind: "open", count: 2 });
});
