import {
  countLabelChars,
  FLAT_LABEL_FONT,
  LABEL_INSET,
  type LabelFont,
  measureLabelWidth,
  ORBITAL_LABEL_CHARS,
  ORRERY_LABEL_CHARS,
  ORRERY_LABEL_FONT,
  RING_LABEL_FONT,
  TUNNEL_LABEL_CHARS,
  WIDEST_ORRERY_LABEL,
} from "./labels";

test("each view cuts its labels at its own length", () => {
  expect([ORBITAL_LABEL_CHARS, ORRERY_LABEL_CHARS, TUNNEL_LABEL_CHARS]).toEqual([22, 26, 28]);
});

test.each<[string, LabelFont, number]>([
  ["a flat spoke or line label takes 7px a character", FLAT_LABEL_FONT, 7],
  ["an orrery spoke label takes 0.62em of 11px a character", ORRERY_LABEL_FONT, 0.62 * 11],
  ["a ring label takes 0.8em of 11px a character", RING_LABEL_FONT, 0.8 * 11],
])("measureLabelWidth: %s", (_, font, perChar) => {
  expect(measureLabelWidth(10, font)).toBeCloseTo(10 * perChar, 9);
  expect(measureLabelWidth(0, font)).toBe(0);
});

test("countLabelChars counts the whole characters that fit, dropping a partial one", () => {
  expect(countLabelChars(70, FLAT_LABEL_FONT)).toBe(10);
  expect(countLabelChars(76, FLAT_LABEL_FONT)).toBe(10);
  expect(countLabelChars(6, FLAT_LABEL_FONT)).toBe(0);
});

test("the widest orrery label is a whole cut label in its font plus its inset", () => {
  expect(LABEL_INSET).toBe(14);
  expect(WIDEST_ORRERY_LABEL).toBeCloseTo(26 * 0.62 * 11 + 14, 9);
});
