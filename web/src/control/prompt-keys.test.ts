import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../state/app";
import type { Command, CommandDesk, Sending } from "./desk";
import { type PickedAttachment, PromptControl, SEND_KEY } from "./prompt-keys";

test("the key the send button names is the one the prompt sends with", () => {
  const prompt = new PromptControl({ desk: {} as CommandDesk, dispatch: () => {} });
  const state: AppState = INITIAL_STATE;

  expect(prompt.keys(state).map(({ key, description }) => [key, description])).toContainEqual([
    SEND_KEY,
    "Send",
  ]);
});

test("enter, shift+enter and esc work while typing, i not; i focuses the box and esc blurs it", () => {
  const prompt = new PromptControl({ desk: {} as CommandDesk, dispatch: () => {} });
  const calls: string[] = [];
  prompt.attach({ focus: () => calls.push("focus"), blur: () => calls.push("blur") });
  const keys = prompt.keys(INITIAL_STATE);

  expect(keys.map(({ key, whileTyping }) => [key, whileTyping])).toEqual([
    [SEND_KEY, true],
    ["shift+enter", true],
    ["esc", true],
    ["i", undefined],
  ]);
  for (const key of ["i", "shift+enter", "esc"]) {
    keys.find((binding) => binding.key === key)?.run();
  }
  expect(calls).toEqual(["focus", "blur"]);
});

function preparePrompt() {
  const sent: [Command, Sending][] = [];
  let state: AppState = INITIAL_STATE;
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

function pick(name: string, text: string): PickedAttachment {
  const bytes = new TextEncoder().encode(text);
  return { name, size: bytes.length, arrayBuffer: async () => bytes.buffer as ArrayBuffer };
}

function pickRecorded(name: string, size: number) {
  const reads: string[] = [];
  const picked: PickedAttachment = {
    name,
    size,
    arrayBuffer: async () => {
      reads.push(name);
      return new ArrayBuffer(0);
    },
  };
  return { picked, reads };
}

test("enter with text and a file attached sends both, the file in base64", async () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("Build this");
  await prompt.attachFiles(state(), [pick("spec.md", "# Spec")]);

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
  await prompt.attachFiles(state(), [pick("spec.md", "# Spec")]);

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
  await prompt.attachFiles(state(), [pick("spec.md", "# Spec")]);
  prompt.submit(state());

  sent[0]?.[1].accepted?.({ type: "command_accepted", command_id: "c1" });

  expect(state().prompt).toMatchObject({ text: "", files: [], note: null });
});

test("a refused message keeps its text and files, its refusal by the prompt", async () => {
  const { prompt, sent, state, type } = preparePrompt();
  type("Build this");
  await prompt.attachFiles(state(), [pick("spec.md", "# Spec")]);
  prompt.submit(state());

  sent[0]?.[1].why?.("spec.md: not UTF-8 text without NUL bytes");

  expect(state().prompt.text).toBe("Build this");
  expect(state().prompt.files.map(({ name }) => name)).toEqual(["spec.md"]);
  expect(state().prompt.note).toBe("spec.md: not UTF-8 text without NUL bytes");
});

test("a file larger than one chunk of bytes is encoded whole", async () => {
  const { prompt, state } = preparePrompt();
  const text = "x".repeat(70_000);

  await prompt.attachFiles(state(), [pick("big.txt", text)]);

  expect(state().prompt.files).toMatchObject([{ size: 70_000, content: btoa(text) }]);
});

test("a file refused isn't attached, its refusal by the prompt", async () => {
  const { prompt, state } = preparePrompt();

  await prompt.attachFiles(state(), [pick("spec.docx", "x")]);

  expect(state().prompt.files).toEqual([]);
  expect(state().prompt.note).toBe("spec.docx: not a text file, PDF or image");
});

test("files that can't be read say so by the prompt", async () => {
  const { prompt, state } = preparePrompt();
  const unreadable = {
    name: "spec.md",
    size: 6,
    arrayBuffer: () => Promise.reject(new Error("gone")),
  };

  await prompt.attachFiles(state(), [unreadable]);

  expect(state().prompt.files).toEqual([]);
  expect(state().prompt.note).toBe("Can't read the files attached: Error: gone");
});

test("a file too big for its kind is refused by its size without being read", async () => {
  const { prompt, state } = preparePrompt();
  const { picked, reads } = pickRecorded("big.pdf", 21_000_000);

  await prompt.attachFiles(state(), [picked]);

  expect(state().prompt.note).toBe("big.pdf: over 20 MB");
  expect(reads).toEqual([]);
});

test("a file of an unknown extension is refused by its name without being read", async () => {
  const { prompt, state } = preparePrompt();
  const { picked, reads } = pickRecorded("movie.mp4", 700_000_000);

  await prompt.attachFiles(state(), [picked]);

  expect(state().prompt.note).toBe("movie.mp4: not a text file, PDF or image");
  expect(reads).toEqual([]);
});

test("only the files taken are read, the note naming the first refused", async () => {
  const { prompt, state } = preparePrompt();
  const big = pickRecorded("big.pdf", 21_000_000);

  await prompt.attachFiles(state(), [pick("a.md", "a"), big.picked, pick("b.md", "b")]);

  expect(state().prompt.files.map(({ name }) => name)).toEqual(["a.md", "b.md"]);
  expect(state().prompt.note).toBe("big.pdf: over 20 MB");
  expect(big.reads).toEqual([]);
});

test("a file refused wins the note over one that can't be read", async () => {
  const { prompt, state } = preparePrompt();
  const big = pickRecorded("big.pdf", 21_000_000);
  const unreadable = {
    name: "gone.md",
    size: 4,
    arrayBuffer: () => Promise.reject(new Error("gone")),
  };

  await prompt.attachFiles(state(), [pick("a.md", "a"), big.picked, unreadable]);

  expect(state().prompt.files.map(({ name }) => name)).toEqual(["a.md"]);
  expect(state().prompt.note).toBe("big.pdf: over 20 MB");
  expect(big.reads).toEqual([]);
});

test("a file that can't be read is left out, the others that read attached", async () => {
  const { prompt, state } = preparePrompt();
  const unreadable = {
    name: "gone.md",
    size: 4,
    arrayBuffer: () => Promise.reject(new Error("gone")),
  };

  await prompt.attachFiles(state(), [pick("spec.md", "# Spec"), unreadable]);

  expect(state().prompt.files.map(({ name }) => name)).toEqual(["spec.md"]);
  expect(state().prompt.note).toBe("Can't read the files attached: Error: gone");
});

test("attaching no files changes nothing", async () => {
  const { prompt, state } = preparePrompt();
  const before = state();

  await prompt.attachFiles(state(), []);

  expect(state()).toBe(before);
});

test("a file removed is no longer attached", async () => {
  const { prompt, state } = preparePrompt();
  await prompt.attachFiles(state(), [pick("a.md", "a"), pick("b.md", "b")]);

  prompt.removeFile(0);

  expect(state().prompt.files.map(({ name }) => name)).toEqual(["b.md"]);
});
