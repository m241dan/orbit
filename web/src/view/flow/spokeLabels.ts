/**
 * The orrery's spoke labels as `.l3` draws them: how many characters show and how wide the widest
 * is, shared by the orrery and the framing that keeps room for them, and importing neither.
 */

/** How many characters of a spoke's label, its `#id` among them, show before it's cut with an ellipsis. */
export const LABEL_CHARS = 26;

/**
 * A spoke label's size as `.l3` draws it: its font's size in pixels, each character's width in
 * ems, and the pixels its padding and border add across, both sides together.
 */
export const LABEL_FONT_SIZE = 11;
export const LABEL_CHAR_EMS = 0.62;
export const LABEL_INSET = 14;

/**
 * The width in pixels of the widest a spoke's label is drawn, cut to `LABEL_CHARS`: how far a
 * label hung from its side reaches past its anchor.
 */
export function measureWidestLabel(): number {
  return LABEL_CHARS * LABEL_CHAR_EMS * LABEL_FONT_SIZE + LABEL_INSET;
}
