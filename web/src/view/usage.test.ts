/** How tokens and cost read. */

import { addUsage, costText, isSpent, NO_COST, tokenText, totalTokens, usageLabel } from "./usage";

test.each([
  [0, "0"],
  [999, "999"],
  [1_000, "1k"],
  [1_250, "1.2k"],
  [14_900, "14k"],
  [1_234_567, "1.2M"],
  [2_000_000, "2M"],
])("%i tokens read %s", (count, text) => {
  expect(tokenText(count)).toBe(text);
});

test("every kind of token counts", () => {
  expect(
    totalTokens({
      input_tokens: 1,
      output_tokens: 2,
      cache_creation_input_tokens: 3,
      cache_read_input_tokens: 4,
    }),
  ).toBe(10);
});

test("the cost says dollars, credits or both, and nothing for neither", () => {
  expect(costText({ cost_usd: 1.2 })).toBe("$1.20");
  expect(costText({ credits: 0.62 })).toBe("0.62 credits");
  expect(costText({ cost_usd: 1.2, credits: 0.62 })).toBe("$1.20 · 0.62 credits");
  expect(costText({})).toBe("");
});

test("the label says tokens and cost, $0.00 for none, and credits alone without tokens", () => {
  expect(usageLabel({ input_tokens: 1_200_000, cost_usd: 0.84 })).toBe("1.2M tok · $0.84");
  expect(usageLabel({ output_tokens: 10 })).toBe("10 tok · $0.00");
  expect(usageLabel({ credits: 0.62 })).toBe("0.62 credits");
});

test("a usage with no tokens shows only its cost, NO_COST for none", () => {
  expect(usageLabel({ cost_usd: 0.22 })).toBe("$0.22");
  expect(usageLabel({ input_tokens: 1_200, cost_usd: 0.22 })).toBe("1.2k tok · $0.22");
  expect(usageLabel({ input_tokens: 0, cost_usd: 0 })).toBe(NO_COST);
});

test("a usage is spent once anything in it isn't zero", () => {
  expect(isSpent({})).toBe(false);
  expect(isSpent({ input_tokens: 0, cost_usd: 0 })).toBe(false);
  expect(isSpent({ turns: 1 })).toBe(true);
});

test("usages add up kind by kind, a kind one lacks counting as none", () => {
  expect(addUsage({ input_tokens: 10, cost_usd: 0.5 }, { input_tokens: 5, credits: 1 })).toEqual({
    cache_creation_input_tokens: 0,
    cache_read_input_tokens: 0,
    cost_usd: 0.5,
    credits: 1,
    duration_ms: 0,
    input_tokens: 15,
    output_tokens: 0,
    turns: 0,
  });
});
