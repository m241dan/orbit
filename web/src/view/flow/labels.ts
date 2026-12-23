export const ORBITAL_LABEL_CHARS = 22;

/** `size` in pixels, `charEms` each character's width in ems. */
export interface LabelFont {
  readonly size: number;
  readonly charEms: number;
}

export const FLAT_LABEL_FONT: LabelFont = { size: 7, charEms: 1 };

/** As `.orbital-ring-label` draws them, uppercase and letter-spaced. */
export const RING_LABEL_FONT: LabelFont = { size: 11, charEms: 0.8 };

export function measureLabelWidth(chars: number, font: LabelFont): number {
  return chars * font.charEms * font.size;
}

export function countLabelChars(width: number, font: LabelFont): number {
  return Math.floor(width / (font.charEms * font.size));
}
