/** The composer's attachments: which may be added, why one is refused, and their words. */

import {
  checkAttaching,
  findMediaType,
  listAttachments,
  type PromptFile,
  refuseAttaching,
  wordFile,
} from "./attachments";

const MB = 1_000_000;

/** A file attached, named `name`, of `size` bytes. */
function makeAttached(name: string, size: number): PromptFile {
  return { name, mediaType: findMediaType(name), size, content: "" };
}

test("a text file over 5 MB is refused, naming it", () => {
  expect(checkAttaching([], "notes.md", 6 * MB)).toBe("notes.md: over 5 MB");
});

test("a sixth file is refused", () => {
  const five = ["a.md", "b.md", "c.md", "d.md", "e.md"].map((name) => makeAttached(name, 10));

  expect(checkAttaching(five, "f.md", 10)).toBe("6 files: at most 5 per message");
});

test("a Word document is refused as not a text file, PDF or image", () => {
  expect(checkAttaching([], "spec.docx", 10)).toBe("spec.docx: not a text file, PDF or image");
});

test("a PDF of 1 MB is accepted", () => {
  expect(checkAttaching([], "spec.pdf", MB)).toBeNull();
});

test("an image over 5 MB is refused", () => {
  expect(checkAttaching([], "shot.PNG", 5 * MB + 1)).toBe("shot.PNG: over 5 MB");
});

test("a file taking the files attached over 40 MB in all is refused", () => {
  const two = [makeAttached("a.pdf", 20 * MB), makeAttached("b.pdf", 19 * MB)];

  expect(checkAttaching(two, "c.md", 2 * MB)).toBe("3 files: over 40 MB per message");
});

test("a file bringing the files attached to exactly 40 MB is accepted", () => {
  const two = [makeAttached("a.pdf", 20 * MB), makeAttached("b.pdf", 18 * MB)];

  expect(checkAttaching(two, "c.md", 2 * MB)).toBeNull();
});

test.each([
  ["notes", "notes"],
  [".md", ".md"],
  ["..md", "..md"],
])("%s has no extension known", (name, shown) => {
  expect(checkAttaching([], name, 1)).toBe(`${shown}: not a text file, PDF or image`);
});

test.each([
  ["spec.md", "text/markdown"],
  ["notes.TXT", "text/plain"],
  ["shot.jpeg", "image/jpeg"],
  ["spec.pdf", "application/pdf"],
  ["spec.docx", "application/octet-stream"],
])("%s is sent as %s", (name, mediaType) => {
  expect(findMediaType(name)).toBe(mediaType);
});

test("the planner takes attachments", () => {
  expect(refuseAttaching("planner")).toBeNull();
});

test("another role takes none, saying only the planner reads them", () => {
  expect(refuseAttaching("architect")).toBe(
    "Architect can't take attachments; only the planner reads them.",
  );
});

test("a file's chip names it and its size", () => {
  expect(wordFile({ name: "spec.md", size: 12_000 })).toBe("spec.md · 12 KB");
});

test("the files attached are sent with their media types and content", () => {
  const file = { name: "spec.md", mediaType: "text/markdown", size: 2, content: "aGk=" };

  expect(listAttachments([file])).toEqual([
    { name: "spec.md", media_type: "text/markdown", content: "aGk=" },
  ]);
});
