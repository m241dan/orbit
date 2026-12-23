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

export const ATTACH_LABEL = "Attach files";

export const ATTACHED_FILES_LABEL = "Attached files";

export const SENT_FILES_LABEL = "Files sent";

export function wordRemoveLabel(name: string): string {
  return `Remove ${name}`;
}

export interface PromptFile {
  readonly name: string;
  readonly mediaType: string;
  readonly size: number;
  readonly content: string;
}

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

function findExtension(name: string): string {
  const dot = name.lastIndexOf(".");
  const leading = name.slice(0, dot).replace(/^\.+/, "");
  return dot <= 0 || leading === "" ? "" : name.slice(dot).toLowerCase();
}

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

export function findMediaType(name: string): string {
  return MEDIA_TYPES[findExtension(name)] ?? "application/octet-stream";
}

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

export function refuseAttaching(role: string): string | null {
  const named = `${role.slice(0, 1).toUpperCase()}${role.slice(1)}`;
  return role === PLANNER ? null : `${named} can't take attachments; only the planner reads them.`;
}

export function wordFile(file: Pick<AttachedFile, "name" | "size">): string {
  return `${file.name} · ${wordSize(file.size)}`;
}

export function listAttachments(files: readonly PromptFile[]): Attachment[] {
  return files.map(({ name, mediaType, content }) => ({ name, media_type: mediaType, content }));
}

export function showPrompt(text: string, files: readonly AttachedFile[]): Shown {
  const shown = showPlain(text, "prompt");
  return files.length === 0
    ? shown
    : { ...shown, parts: { part: "files", files: files.map(wordFile) } };
}
