import {
  countLabelChars,
  FLAT_LABEL_FONT,
  type LabelFont,
  measureLabelWidth,
  ORBITAL_LABEL_CHARS,
  RING_LABEL_FONT,
} from "./labels";

test("Orbital cuts its labels at 22 characters", () => {
  expect(ORBITAL_LABEL_CHARS).toBe(22);
});

test.each<[string, LabelFont, number]>([
  ["a flat spoke or line label takes 7px a character", FLAT_LABEL_FONT, 7],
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
