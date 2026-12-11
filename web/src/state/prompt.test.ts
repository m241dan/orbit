/** The prompt's state: attaching files, clearing it once accepted, and who answers in each lane. */

import type { PromptFile } from "../view/attachments";
import {
  acceptPrompt,
  attachFiles,
  chooseAttaching,
  NO_PROMPT,
  removeFile,
  stepAnswering,
} from "./prompt";

const LANES = { planner: "planner", architect: "architect" };

test("an accepted prompt clears the box and the note", () => {
  const prompt = { ...NO_PROMPT, text: "  hello \n", note: "planner is busy" };

  expect(acceptPrompt(prompt, "hello", [])).toEqual(NO_PROMPT);
});

test("an accepted prompt leaves the box as edited since", () => {
  const prompt = { ...NO_PROMPT, text: "hello there" };

  expect(acceptPrompt(prompt, "hello", [])).toBe(prompt);
});

/** A file attached, named `name`, of `size` bytes. */
function makeFile(name: string, size = 10): PromptFile {
  return { name, mediaType: "text/markdown", size, content: "aGk=" };
}

test("an accepted prompt clears the files sent with its text", () => {
  const files = [makeFile("spec.md")];
  const prompt = { ...NO_PROMPT, text: "Build this", files };

  expect(acceptPrompt(prompt, "Build this", files)).toEqual(NO_PROMPT);
});

test("an accepted prompt keeps files attached since", () => {
  const sent = [makeFile("spec.md")];
  const prompt = { ...NO_PROMPT, text: "", files: [...sent, makeFile("more.md")] };

  expect(acceptPrompt(prompt, "", sent)).toBe(prompt);
});

test("an accepted prompt keeps files other than those sent", () => {
  const prompt = { ...NO_PROMPT, text: "", files: [makeFile("other.md")] };

  expect(acceptPrompt(prompt, "", [makeFile("spec.md")])).toBe(prompt);
});

test("files attached join those already there, clearing the note", () => {
  const prompt = { ...NO_PROMPT, files: [makeFile("a.md")], note: "planner is busy" };

  expect(attachFiles(prompt, [makeFile("b.md"), makeFile("c.md")], null)).toEqual({
    ...prompt,
    files: [makeFile("a.md"), makeFile("b.md"), makeFile("c.md")],
    note: null,
  });
});

test("a file refused isn't attached and its refusal shows in the note", () => {
  const attached = attachFiles(
    NO_PROMPT,
    [makeFile("a.md"), makeFile("spec.docx"), makeFile("b.md")],
    null,
  );

  expect(attached.files.map(({ name }) => name)).toEqual(["a.md", "b.md"]);
  expect(attached.note).toBe("spec.docx: not a text file, PDF or image");
});

test("the note names the first of several files refused", () => {
  const attached = attachFiles(
    NO_PROMPT,
    [makeFile("a.docx"), makeFile("big.md", 6_000_000)],
    null,
  );

  expect(attached.files).toEqual([]);
  expect(attached.note).toBe("a.docx: not a text file, PDF or image");
});

test("files attached while the role takes none are refused with its reason", () => {
  const refusal = "Architect can't take attachments; only the planner reads them.";

  expect(attachFiles(NO_PROMPT, [makeFile("a.md")], refusal)).toEqual({
    ...NO_PROMPT,
    note: refusal,
  });
});

test("files are chosen by name and size against those attached and those chosen before", () => {
  const offered = [
    { name: "a.pdf", size: 15_000_000 },
    { name: "b.pdf", size: 15_000_000 },
    { name: "c.pdf", size: 15_000_000 },
  ];

  expect(chooseAttaching([{ size: 5_000_000 }], offered, null)).toEqual({
    accepted: offered.slice(0, 2),
    note: "4 files: over 40 MB per message",
  });
});

test("no file is chosen while the role takes none, its reason the note", () => {
  const refusal = "Architect can't take attachments; only the planner reads them.";

  expect(chooseAttaching([], [{ name: "a.md", size: 1 }], refusal)).toEqual({
    accepted: [],
    note: refusal,
  });
});

test("a file removed leaves the others", () => {
  const prompt = { ...NO_PROMPT, files: [makeFile("a.md"), makeFile("b.md"), makeFile("c.md")] };

  expect(removeFile(prompt, 1).files.map(({ name }) => name)).toEqual(["a.md", "c.md"]);
});

test("a message sent to a conversational role has it answer in its lane", () => {
  const sent = { type: "message_sent", agent: "architect", command_id: "c", text: "hi" } as const;

  expect(stepAnswering({}, sent, LANES)).toEqual({ architect: "architect" });
});

test("a message sent to a role not listed answers in no lane known", () => {
  const sent = { type: "message_sent", agent: "ghost", command_id: "c", text: "hi" } as const;
  const answering = {};

  expect(stepAnswering(answering, sent, LANES)).toBe(answering);
});

test("a lane once free has no one answering", () => {
  const freed = { type: "busy_changed", busy: false, lane: "planner" } as const;

  expect(stepAnswering({ planner: "planner", work: "x" }, freed, LANES)).toEqual({ work: "x" });
});

test("a lane named by none is the work lane", () => {
  const freed = { type: "busy_changed", busy: false } as const;

  expect(stepAnswering({ work: "x" }, freed, LANES)).toEqual({});
});

test("a lane growing busy keeps who answers", () => {
  const busy = { type: "busy_changed", busy: true, lane: "planner" } as const;
  const answering = { planner: "planner" };

  expect(stepAnswering(answering, busy, LANES)).toBe(answering);
});
