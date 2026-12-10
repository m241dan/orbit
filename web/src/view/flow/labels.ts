/**
 * Flow's label metrics, owned here once: how many characters each view's labels show before
 * they're cut, the fonts they're drawn in, and how wide a label of so many characters is
 * estimated to be. It imports no other module of the project, so every tab and the framing may
 * use it without an import cycle.
 */

/** How many characters of a spoke's label Orbital 2D shows before it's cut with an ellipsis. */
export const ORBITAL_LABEL_CHARS = 22;

/** How many characters of a spoke's label, its `#id` among them, the orrery shows before it's cut. */
export const ORRERY_LABEL_CHARS = 26;

/** How many characters of a line's title the tunnel's label shows before it's cut. */
export const TUNNEL_LABEL_CHARS = 28;

/** A label's font as its width is estimated: its size in pixels and each character's width in ems. */
export interface LabelFont {
  readonly size: number;
  readonly charEms: number;
}

/** The font of Orbital 2D's spoke labels and Metro 2D's line labels: about 7px a character. */
export const FLAT_LABEL_FONT: LabelFont = { size: 7, charEms: 1 };

/** The font of the orrery's spoke labels as `.l3` draws them. */
export const ORRERY_LABEL_FONT: LabelFont = { size: 11, charEms: 0.62 };

/** The font of Orbital 2D's ring labels as `.orbital-ring-label` draws them, uppercase and letter-spaced. */
export const RING_LABEL_FONT: LabelFont = { size: 11, charEms: 0.8 };

/** The pixels an orrery label's padding and border add across, both sides together. */
export const LABEL_INSET = 14;

/** The width in pixels `chars` characters take in `font`. */
export function measureLabelWidth(chars: number, font: LabelFont): number {
  return chars * font.charEms * font.size;
}

/** How many whole characters of `font` fit in `width` pixels. */
export function countLabelChars(width: number, font: LabelFont): number {
  return Math.floor(width / (font.charEms * font.size));
}

/**
 * The width in pixels of the widest an orrery spoke's label is drawn, cut to
 * `ORRERY_LABEL_CHARS`: how far a label hung from its side reaches past its anchor.
 */
export const WIDEST_ORRERY_LABEL =
  measureLabelWidth(ORRERY_LABEL_CHARS, ORRERY_LABEL_FONT) + LABEL_INSET;
