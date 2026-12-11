/** The prompt's keys, apart from the app, and sending its text with the files attached. */

import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import type { Command, CommandDesk, Sending } from "./desk";
import { type PickedAttachment, PromptControl, SEND_KEY } from "./prompt-keys";

test("the key the send button names is the one the selected prompt sends with", () => {
  const prompt = new PromptControl({ desk: {} as CommandDesk, dispatch: () => {} });
  const state: AppState = { ...INITIAL_STATE, selected: "prompt" };

  expect(prompt.keys(state).map(({ key, description }) => [key, description])).toContainEqual([
    SEND_KEY,
    "Send",
  ]);
});

/** A prompt over the app's own reducer, recording the commands it sends and how each is answered. */
function preparePrompt() {
  const sent: [Command, Sending][] = [];
  let state: AppState = { ...INITIAL_STATE, selected: "prompt" };
  const dispatch = (event: AppEvent) => {
    state = reduce(state, event);
  };
  const desk = {
    send: (command: Command, sending: Sending = {}) => {
      sent.push([command, sending]);
      return true;
    },
  };
  const prompt = new PromptControl({ desk, dispatch });
  return { prompt, sent, state: () => state, type: (text: string) => prompt.type(text) };
}

/** A file named `name` holding `text`, picked to attach. */
function pick(name: string, text: string): PickedAttachment {
  return { name, arrayBuffer: async () => new TextEncoder().encode(text).buffer as ArrayBuffer };
}

test("enter with text and a file attached sends both, the file in base64", async () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("Build this");
  await prompt.attachFiles([pick("spec.md", "# Spec")]);

  prompt.submit(state());

  expect(sent.map(([command]) => command)).toEqual([
    {
      type: "send_message",
      agent: "planner",
      text: "Build this",
      attachments: [{ name: "spec.md", media_type: "text/markdown", content: btoa("# Spec") }],
    },
  ]);
});

test("enter with only a file attached sends it with empty text", async () => {
  const { prompt, sent, state } = preparePrompt();
  await prompt.attachFiles([pick("spec.md", "# Spec")]);

  prompt.submit(state());

  expect(sent.map(([command]) => command)).toMatchObject([{ text: "", attachments: [{}] }]);
});

test("enter with neither text nor files sends nothing", () => {
  const { prompt, sent, state } = preparePrompt();

  prompt.submit(state());

  expect(sent).toEqual([]);
});

test("text alone is sent without attachments", () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("hello");

  prompt.submit(state());

  expect(sent.map(([command]) => command)).toEqual([
    { type: "send_message", agent: "planner", text: "hello" },
  ]);
});

test("an accepted message clears its text and files", async () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("Build this");
  await prompt.attachFiles([pick("spec.md", "# Spec")]);
  prompt.submit(state());

  sent[0]?.[1].accepted?.({ type: "command_accepted", command_id: "c1" });

  expect(state().prompt).toMatchObject({ text: "", files: [], note: null });
});

test("a refused message keeps its text and files, its refusal by the prompt", async () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("Build this");
  await prompt.attachFiles([pick("spec.md", "# Spec")]);
  prompt.submit(state());

  sent[0]?.[1].why?.("spec.md: not UTF-8 text without NUL bytes");

  expect(state().prompt.text).toBe("Build this");
  expect(state().prompt.files.map(({ name }) => name)).toEqual(["spec.md"]);
  expect(state().prompt.note).toBe("spec.md: not UTF-8 text without NUL bytes");
});

test("a file larger than one chunk of bytes is encoded whole", async () => {
  const { prompt, state } = preparePrompt();
  const text = "x".repeat(70_000);

  await prompt.attachFiles([pick("big.txt", text)]);

  expect(state().prompt.files).toMatchObject([{ size: 70_000, content: btoa(text) }]);
});

test("a file refused isn't attached, its refusal by the prompt", async () => {
  const { prompt, state } = preparePrompt();

  await prompt.attachFiles([pick("spec.docx", "x")]);

  expect(state().prompt.files).toEqual([]);
  expect(state().prompt.note).toBe("spec.docx: not a text file, PDF or image");
});

test("files that can't be read say so by the prompt", async () => {
  const { prompt, state } = preparePrompt();
  const unreadable = { name: "spec.md", arrayBuffer: () => Promise.reject(new Error("gone")) };

  await prompt.attachFiles([unreadable]);

  expect(state().prompt.files).toEqual([]);
  expect(state().prompt.note).toBe("Can't read the files attached: Error: gone");
});

test("attaching no files changes nothing", async () => {
  const { prompt, state } = preparePrompt();
  const before = state();

  await prompt.attachFiles([]);

  expect(state()).toBe(before);
});

test("a file removed is no longer attached", async () => {
  const { prompt, state } = preparePrompt();
  await prompt.attachFiles([pick("a.md", "a"), pick("b.md", "b")]);

  prompt.removeFile(0);

  expect(state().prompt.files.map(({ name }) => name)).toEqual(["b.md"]);
});
