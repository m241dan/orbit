/**
 * The composer's attachments: which may be added and why one is refused, as the cases Python's
 * tests share say, and their words.
 */

import cases from "../link/attachments.cases.json";
import {
  checkAttaching,
  findMediaType,
  listAttachments,
  refuseAttaching,
  wordFile,
} from "./attachments";

test.each(cases.checks)("$case", ({ attached, name, size, reason }) => {
  expect(checkAttaching(attached, name, size)).toBe(reason);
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

test.each(cases.roles)("$role is refused attachments with $refusal", ({ role, refusal }) => {
  expect(refuseAttaching(role)).toBe(refusal);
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
