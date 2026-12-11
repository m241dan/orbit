/**
 * The files the composer attaches, as `orbit.protocol.attachments`' `check_names_and_sizes` checks
 * them: which may be added to those attached, why one is refused, the media type each is sent
 * with, and the words of their chips, in the composer and on the prompts sent. Its refusals pass
 * the cases in `../link/attachments.cases.json`, which Python's tests check too.
 */

import {
  IMAGE_EXTENSIONS,
  MAX_FILES,
  MAX_IMAGE_BYTES,
  MAX_MESSAGE_BYTES,
  MAX_PDF_BYTES,
  MAX_TEXT_BYTES,
  PDF_EXTENSIONS,
  TEXT_EXTENSIONS,
  wordSize,
} from "../link/attachments";
import type { AttachedFile, Attachment } from "../protocol";
import { PLANNER, type Shown, showPlain } from "./transcript";

/** The aria-label and title of the composer's attach button. */
export const ATTACH_LABEL = "Attach files";

/** The label of the composer's list of the files attached. */
export const ATTACHED_FILES_LABEL = "Attached files";

/** The label of the list of the files a prompt sent carried. */
export const SENT_FILES_LABEL = "Files sent";

/** The label of the ✕ removing the file `name` from the composer. */
export function wordRemoveLabel(name: string): string {
  return `Remove ${name}`;
}

/** A file attached in the composer: its `name`, its `mediaType`, its `size` in bytes, and its `content` in base64. */
export interface PromptFile {
  readonly name: string;
  readonly mediaType: string;
  readonly size: number;
  readonly content: string;
}

/** The kind of an attached file: text, a PDF or an image. */
type AttachmentKind = "text" | "pdf" | "image";

const MAX_BYTES: Readonly<Record<AttachmentKind, number>> = {
  text: MAX_TEXT_BYTES,
  pdf: MAX_PDF_BYTES,
  image: MAX_IMAGE_BYTES,
};

const MEDIA_TYPES: Readonly<Record<string, string>> = {
  ".md": "text/markdown",
  ".txt": "text/plain",
  ".toml": "application/toml",
  ".json": "application/json",
  ".yaml": "application/yaml",
  ".yml": "application/yaml",
  ".pdf": "application/pdf",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
};

/** The extension of `name`, lower case with its dot, or empty for none, as `posixpath.splitext`. */
function findExtension(name: string): string {
  const dot = name.lastIndexOf(".");
  const leading = name.slice(0, dot).replace(/^\.+/, "");
  return dot <= 0 || leading === "" ? "" : name.slice(dot).toLowerCase();
}

/** The kind `name`'s extension says, ignoring case, or none for any other extension. */
function findKindByName(name: string): AttachmentKind | null {
  const extension = findExtension(name);
  const has = (extensions: readonly string[]) => extensions.includes(extension);
  if (has(TEXT_EXTENSIONS)) {
    return "text";
  }
  if (has(PDF_EXTENSIONS)) {
    return "pdf";
  }
  return has(IMAGE_EXTENSIONS) ? "image" : null;
}

/** The media type the file `name` is sent with, by its extension; `application/octet-stream` for others. */
export function findMediaType(name: string): string {
  return MEDIA_TYPES[findExtension(name)] ?? "application/octet-stream";
}

/**
 * Why the file `name` of `size` bytes can't join the files `attached`, as the control plane would
 * refuse them: more than a message carries, a kind of no extension known, over its kind's limit,
 * or over a message's in all; none when it can.
 */
export function checkAttaching(
  attached: readonly Pick<PromptFile, "size">[],
  name: string,
  size: number,
): string | null {
  const count = attached.length + 1;
  if (count > MAX_FILES) {
    return `${count} files: at most ${MAX_FILES} per message`;
  }
  const kind = findKindByName(name);
  if (kind === null) {
    return `${name}: not a text file, PDF or image`;
  }
  if (size > MAX_BYTES[kind]) {
    return `${name}: over ${wordSize(MAX_BYTES[kind])}`;
  }
  const total = attached.reduce((sum, file) => sum + file.size, size);
  return total > MAX_MESSAGE_BYTES
    ? `${count} files: over ${wordSize(MAX_MESSAGE_BYTES)} per message`
    : null;
}

/**
 * Why the role named `role` takes no attachments, as `check_role` refuses them, its name's first
 * letter upper case and the rest as it is; none for the planner, which reads them.
 */
export function refuseAttaching(role: string): string | null {
  const named = `${role.slice(0, 1).toUpperCase()}${role.slice(1)}`;
  return role === PLANNER ? null : `${named} can't take attachments; only the planner reads them.`;
}

/** A file's chip: its `name` and `size` in words, `spec.md · 12 KB`. */
export function wordFile(file: Pick<AttachedFile, "name" | "size">): string {
  return `${file.name} · ${wordSize(file.size)}`;
}

/** The `files` attached, as `SendMessage` carries them. */
export function listAttachments(files: readonly PromptFile[]): Attachment[] {
  return files.map(({ name, mediaType, content }) => ({ name, media_type: mediaType, content }));
}

/**
 * Your prompt of `text`, with a chip for each of the `files` it carried under it, if any, as
 * `MessageSent` names them.
 */
export function showPrompt(text: string, files: readonly AttachedFile[]): Shown {
  const shown = showPlain(text, "prompt");
  return files.length === 0
    ? shown
    : { ...shown, parts: { part: "files", files: files.map(wordFile) } };
}
