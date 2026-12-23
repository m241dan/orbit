export const ORBITAL_LABEL_CHARS = 22;

export const ORRERY_LABEL_CHARS = 26;

export const TUNNEL_LABEL_CHARS = 28;

/** `size` in pixels, `charEms` each character's width in ems. */
export interface LabelFont {
  readonly size: number;
  readonly charEms: number;
}

export const FLAT_LABEL_FONT: LabelFont = { size: 7, charEms: 1 };

/** As `.l3` draws them. */
export const ORRERY_LABEL_FONT: LabelFont = { size: 11, charEms: 0.62 };

/** As `.orbital-ring-label` draws them, uppercase and letter-spaced. */
export const RING_LABEL_FONT: LabelFont = { size: 11, charEms: 0.8 };

/** The pixels an orrery label's padding and border add across, both sides together. */
export const LABEL_INSET = 14;

export function measureLabelWidth(chars: number, font: LabelFont): number {
  return chars * font.charEms * font.size;
}

export function countLabelChars(width: number, font: LabelFont): number {
  return Math.floor(width / (font.charEms * font.size));
}

export const WIDEST_ORRERY_LABEL =
  measureLabelWidth(ORRERY_LABEL_CHARS, ORRERY_LABEL_FONT) + LABEL_INSET;
