/**
 * The kinds of files a message may carry and their limits, mirroring `orbit.protocol.attachments`;
 * `tests/test_web_attachments.py` holds the two equal. A size in MB is a million bytes.
 */

/** The extensions of text files, which must be UTF-8 without NUL bytes. */
export const TEXT_EXTENSIONS = [".md", ".txt", ".toml", ".json", ".yaml", ".yml"] as const;

/** The extensions of PDFs, whose content starts `%PDF-`. */
export const PDF_EXTENSIONS = [".pdf"] as const;

/** The extensions of images, told by their magic bytes. */
export const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".gif", ".webp"] as const;

/** The most bytes a text file may hold. */
export const MAX_TEXT_BYTES = 5_000_000;

/** The most bytes a PDF may hold. */
export const MAX_PDF_BYTES = 20_000_000;

/** The most pages a PDF may have, which the control plane counts. */
export const MAX_PDF_PAGES = 100;

/** The most bytes an image may hold. */
export const MAX_IMAGE_BYTES = 5_000_000;

/** The most files a message may carry. */
export const MAX_FILES = 5;

/** The most bytes a message's files may hold in all. */
export const MAX_MESSAGE_BYTES = 40_000_000;
