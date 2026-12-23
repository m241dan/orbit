/** Mirrors `orbit.protocol.attachments`; `tests/test_web_attachments.py` holds the two equal. */

export const TEXT_EXTENSIONS = [".md", ".txt", ".toml", ".json", ".yaml", ".yml"] as const;

export const PDF_EXTENSIONS = [".pdf"] as const;

export const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".gif", ".webp"] as const;

export const MAX_TEXT_BYTES = 5_000_000;

export const MAX_PDF_BYTES = 20_000_000;

export const MAX_PDF_PAGES = 100;

export const MAX_IMAGE_BYTES = 5_000_000;

export const MAX_FILES = 5;

export const MAX_MESSAGE_BYTES = 40_000_000;

export function wordSize(size: number): string {
  if (size < 1_000) {
    return `${size} B`;
  }
  const kilobytes = Math.floor((size + 500) / 1_000);
  if (kilobytes < 1_000) {
    return `${kilobytes} KB`;
  }
  const tenths = Math.floor((size + 50_000) / 100_000);
  const tenth = tenths % 10;
  const whole = (tenths - tenth) / 10;
  return tenth === 0 ? `${whole} MB` : `${whole}.${tenth} MB`;
}
