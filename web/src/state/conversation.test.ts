/** The conversation's log: replaced by each Snapshot's transcript, extended by live events. */

import type { EventEnvelope, Snapshot } from "../protocol";
import { NO_LAYOUT } from "../view/tabs";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  conversationWithEarlier,
  NO_CONVERSATION,
  workingIn,
} from "./conversation";

type Payload = EventEnvelope["payload"];

/** `payloads` in envelopes, as a Snapshot's transcript holds them. */
function transcript(...payloads: object[]): EventEnvelope[] {
  return payloads.map(
    (payload, index) =>
      ({ seq: index + 1, session: "s1", workspace: "w1", payload }) as unknown as EventEnvelope,
  );
}

/** A Snapshot of session s1 whose transcript holds `payloads`, with `extra` fields. */
function snapshot(payloads: object[], extra: object = {}): Snapshot {
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    tasks: [],
    steps: [],
    transcript: transcript(...payloads),
    ...extra,
  } as unknown as Snapshot;
}

/** The conversation `shown` shows, viewed at time 0. */
function viewed(shown: Snapshot): Conversation {
  return buildConversation(shown, 0, NO_CONVERSATION, NO_LAYOUT);
}

/** `conversation` once each of `payloads` came live, a second apart from time 0. */
function live(conversation: Conversation, ...payloads: object[]): Conversation {
  return payloads.reduce<Conversation>(
    (shown, payload, index) =>
      applyToConversation(shown, payload as Payload, index * 1000, NO_LAYOUT),
    conversation,
  );
}

/** The text and kind of each of `conversation`'s entries, and `dim` while it's thinking. */
function texts(conversation: Conversation): string[] {
  return conversation.entries.map(
    (entry) => `${entry.kind}${entry.turn === null ? "" : " dim"}: ${entry.text}`,
  );
}

const said = (text: string, agent: string | null = "agent-3", turn = "t1") => ({
  type: "assistant_message",
  agent_id: agent,
  turn_id: turn,
  text,
});
const called = (name: string, agent: string | null = "agent-3", call = "k1", turn = "t1") => ({
  type: "tool_call_started",
  agent_id: agent,
  turn_id: turn,
  call_id: call,
  name,
  arguments: {},
});
const finished = (agent: string | null = "agent-3", turn = "t1", extra: object = {}) => ({
  type: "turn_finished",
  agent_id: agent,
  turn_id: turn,
  reason: "completed",
  ...extra,
});

test("a snapshot's transcript shows the user's prompt, then the reply, under fresh ids", () => {
  const shown = viewed(
    snapshot([
      { type: "message_sent", agent: "planner", command_id: "c1", text: "Hi" },
      said("Hello", null),
    ]),
  );

  expect(texts(shown)).toEqual(["prompt: Hi", "assistant dim: Hello"]);
  expect(shown.entries.map((entry) => entry.id)).toEqual([1, 2]);
  expect(shown.entries.map((entry) => entry.speaker)).toEqual([null, null]);
});

const SENT_FILES = [
  { name: "spec.md", media_type: "text/markdown", size: 12_000 },
  { name: "shot.png", media_type: "image/png", size: 3_400_000 },
];

test("a prompt's files show as chips under it, live and replayed", () => {
  const sent = {
    type: "message_sent",
    agent: "planner",
    command_id: "c1",
    text: "Build this",
    attachments: SENT_FILES,
  };
  const files = { part: "files", files: ["spec.md · 12 KB", "shot.png · 3.4 MB"] };

  const replayed = viewed(snapshot([sent])).entries;
  const shown = live(viewed(snapshot([])), sent).entries;

  expect(replayed.map(({ text, parts }) => ({ text, parts }))).toEqual([
    { text: "Build this", parts: files },
  ]);
  expect(shown.map(({ text, parts }) => ({ text, parts }))).toEqual([
    { text: "Build this", parts: files },
  ]);
});

test("a prompt with no files has no chips", () => {
  const sent = { type: "message_sent", agent: "planner", command_id: "c1", text: "Hi" };

  expect(viewed(snapshot([{ ...sent, attachments: [] }])).entries[0]?.parts).toBeNull();
});

test("a snapshot without a transcript, agents, tasks or steps shows nothing", () => {
  const bare = { type: "snapshot", session: { id: "s1", name: "today" } } as unknown as Snapshot;

  expect(viewed(bare)).toEqual({ ...NO_CONVERSATION, generation: 1 });
});

test("a turn's end brightens the messages after its last tool call, and draws its rule", () => {
  const shown = live(
    NO_CONVERSATION,
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    said("Looking"),
    called("Read"),
    said("Found it"),
    said("Done"),
    finished("agent-3", "t1", {
      usage: { duration_ms: 72_000, input_tokens: 1200, output_tokens: 30 },
    }),
  );

  expect(texts(shown)).toEqual([
    "assistant dim: Looking",
    "tool: agent-3: → Read ⊘ no result",
    "assistant: Found it",
    "assistant: Done",
    "rule: agent-3 done · 1m12s · ↑1.2k ↓30",
  ]);
});

test("a turn ending on a tool call brightens nothing, and one in error draws an error rule", () => {
  const shown = live(NO_CONVERSATION, said("Trying"), called("Bash"), {
    ...finished(),
    reason: "error",
  });

  expect(texts(shown)).toEqual([
    "assistant dim: Trying",
    "tool: agent-3: → Bash ⊘ no result",
    "error_rule: agent-3 error",
  ]);
});

test("a turn's end brightens only its own turn's messages", () => {
  const shown = live(
    NO_CONVERSATION,
    said("Trying"),
    called("Bash"),
    finished(),
    said("Answer", "agent-3", "t2"),
    finished("agent-3", "t2"),
  );

  expect(texts(shown)).toEqual([
    "assistant dim: Trying",
    "tool: agent-3: → Bash ⊘ no result",
    "rule: agent-3 done",
    "assistant: Answer",
    "rule: agent-3 done",
  ]);
});

test("a turn's end brightens only its own agent's messages", () => {
  const shown = live(
    NO_CONVERSATION,
    said("Mine", null),
    said("Theirs", "agent-4"),
    finished(null),
  );

  expect(texts(shown)).toEqual(["assistant: Mine", "assistant dim: Theirs", "rule: done"]);
});

test("a finished call's line says how it went; output whose start isn't shown stands alone", () => {
  const output = (call: string, extra: object = {}) => ({
    type: "tool_call_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    call_id: call,
    output: "out",
    ...extra,
  });

  const shown = live(
    NO_CONVERSATION,
    called("Read"),
    output("k1"),
    output("k1"),
    output("k2", { is_error: true }),
  );

  expect(texts(shown)).toEqual([
    "tool: agent-3: → Read ✓ 1 line",
    "tool: agent-3: out",
    "error: agent-3: out",
  ]);
  expect(shown.entries.map((entry) => entry.spinner)).toEqual([null, null, null]);
});

test("a call of no agent's is a line, and its output, unshown, is nobody's", () => {
  const started = {
    type: "tool_call_started",
    turn_id: "t1",
    call_id: "k1",
    name: "Grep",
    arguments: {},
  };
  const output = (call: string) => ({
    type: "tool_call_finished",
    turn_id: "t1",
    call_id: call,
    output: "found",
  });

  const shown = live(NO_CONVERSATION, started, output("k1"), output("k2"));

  expect(texts(shown)).toEqual(["tool: → Grep ✓ 1 match", "tool: found"]);
  expect(shown.entries.map((entry) => entry.agent)).toEqual([null, null]);
});

test("an agent killed after a turn that had no usage turns its rule stopped, without a cost", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "killed" };

  expect(texts(live(NO_CONVERSATION, finished(), exited))).toEqual(["rule: agent-3 stopped"]);
});

test("a request to orbit is a line its reply ticks, and a reply to none shown stands alone", () => {
  const request = {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "r1",
    tool: "complete_task",
    arguments: {},
  };
  const reply = (id: string, extra: object = {}) => ({
    type: "agent_reply",
    agent_id: "agent-3",
    request_id: id,
    text: "ok",
    ...extra,
  });

  const shown = live(NO_CONVERSATION, request, reply("r1"), reply("r9", { is_error: true }));

  expect(texts(shown)).toEqual([
    "request: agent-3 → orbit complete_task ✓ ok",
    "error: orbit → agent-3: ok",
  ]);
});

test("a turn's end ends its tool calls, so their late output shows on its own", () => {
  const output = {
    type: "tool_call_finished",
    agent_id: "agent-3",
    turn_id: "t1",
    call_id: "k1",
    output: "late",
  };

  const shown = live(NO_CONVERSATION, called("Read"), finished(), output);

  expect(texts(shown).at(-1)).toBe("tool: agent-3: late");
});

test("an agent's start ends an earlier run's calls, and names its role", () => {
  const reply = { type: "agent_reply", agent_id: "agent-3", request_id: "r1", text: "ok" };
  const request = { ...reply, type: "agent_request", tool: "get_task", arguments: {} };
  const started = { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "t1" };

  const shown = live(NO_CONVERSATION, request, started, reply);

  expect(texts(shown)).toEqual([
    "tool: agent-3 → orbit get_task ⊘ no reply",
    "agent: ▶ agent-3 (coder) started",
    "agent: orbit → agent-3: ok",
  ]);
  expect(shown.roles).toEqual({ "agent-3": "coder" });
});

test("the planner's agent speaks as nobody, other agents as themselves", () => {
  const started = { type: "agent_started", agent_id: "agent-1", role: "planner", task_id: "t" };
  const shown = viewed(
    snapshot([said("Plan", "agent-1"), said("Code", "agent-2")], {
      agents: [{ agent_id: "agent-1", role: "planner", task_id: "t" }],
    }),
  );

  expect(shown.entries.map((entry) => entry.speaker)).toEqual([null, "agent-2"]);
  expect(live(NO_CONVERSATION, started, said("Plan", "agent-1")).entries[1]?.speaker).toBeNull();
});

test("a stopped agent brightens the answers of the turns it left open, and ends in one rule", () => {
  const shown = live(
    NO_CONVERSATION,
    called("Read"),
    said("Half done"),
    said("Other", "agent-3", "t2"),
    said("Still going", "agent-4"),
    {
      type: "agent_exited",
      agent_id: "agent-3",
      reason: "killed",
    },
  );

  expect(texts(shown)).toEqual([
    "tool: agent-3: → Read ⊘ no result",
    "assistant: Half done",
    "assistant: Other",
    "assistant dim: Still going",
    "rule: agent-3 stopped",
  ]);
  expect(Object.keys(shown.turns.steps)).toEqual([JSON.stringify(["agent-4", "t1"])]);
});

test("an agent killed after its turn finished and a prompt to it turns that turn's rule", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "killed" };
  const prompt = { type: "message_sent", agent: "agent-3", command_id: "c1", text: "Again" };
  const usage = { usage: { duration_ms: 3_000 } };

  const shown = live(NO_CONVERSATION, finished("agent-3", "t1", usage), prompt, exited);

  expect(texts(shown)).toEqual(["rule: agent-3 stopped · 3s · ↑0 ↓0", "prompt: Again"]);
});

test("an agent killed after its turn finished turns that turn's rule stopped", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "killed" };
  const usage = { usage: { duration_ms: 3_000 } };

  const shown = live(NO_CONVERSATION, said("Done"), finished("agent-3", "t1", usage), exited);

  expect(texts(shown)).toEqual(["assistant: Done", "rule: agent-3 stopped · 3s · ↑0 ↓0"]);
  expect(shown.entries.at(-1)?.parts).toEqual({
    part: "rule",
    words: "agent-3 stopped · 3s",
    tokens: "↑0 ↓0",
  });
});

test("an agent crashing after its turn finished turns that turn's rule crashed, words and all", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "crashed" };
  const usage = { usage: { duration_ms: 42_000 } };

  const shown = live(NO_CONVERSATION, finished("agent-3", "t1", usage), exited);

  expect(texts(shown)).toEqual(["error_rule: agent-3 crashed · 42s · ↑0 ↓0"]);
  expect(shown.entries[0]?.parts).toEqual({
    part: "rule",
    words: "agent-3 crashed · 42s",
    tokens: "↑0 ↓0",
  });
});

test("an agent finishing, or after a turn that didn't complete, leaves the rule as it is", () => {
  const exited = (reason: string) => ({ type: "agent_exited", agent_id: "agent-3", reason });
  const stopped = { ...finished(), reason: "cancelled" };

  expect(texts(live(NO_CONVERSATION, finished(), exited("finished"))).at(-1)).toBe(
    "rule: agent-3 done",
  );
  expect(texts(live(NO_CONVERSATION, stopped, exited("crashed"))).at(-1)).toBe(
    "rule: agent-3 stopped",
  );
});

test("a turn starting after a finished one leaves the agent's exit a rule of its own, timed", () => {
  const started = { type: "turn_started", agent_id: "agent-3", turn_id: "t2" };
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "crashed" };

  const shown = live(NO_CONVERSATION, finished(), started, exited);

  expect(texts(shown)).toEqual(["rule: agent-3 done", "error_rule: agent-3 crashed · 1s"]);
});

test("an agent killed after its second turn turns only that turn's rule stopped", () => {
  const started = { type: "turn_started", agent_id: "agent-3", turn_id: "t2" };
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "killed" };

  const shown = live(NO_CONVERSATION, finished(), started, finished("agent-3", "t2"), exited);

  expect(texts(shown)).toEqual(["rule: agent-3 done", "rule: agent-3 stopped · 1s"]);
  expect(shown.entries.map((entry) => entry.parts)).toEqual([
    { part: "rule", words: "agent-3 done", tokens: null },
    { part: "rule", words: "agent-3 stopped · 1s", tokens: null },
  ]);
});

test("a turn of no agent's starting draws nothing, but runs", () => {
  const started = { type: "turn_started", agent_id: null, turn_id: "t1" };

  const shown = live(NO_CONVERSATION, started);

  expect(shown.entries).toEqual([]);
  expect(workingIn(shown)).toEqual([{ agent: null, since: 0, calls: [], requests: [] }]);
});

test("errors, notes and resets show as entries of their own kinds", () => {
  const shown = live(
    NO_CONVERSATION,
    { type: "error_occurred", agent_id: "agent-3", code: "agent_failed", message: "Boom" },
    { type: "error_occurred", code: "internal", message: "Unread" },
    { type: "progress_noted", agent_id: "agent-3", task_id: "t1", note: "tests" },
    { type: "task_gave_up", agent_id: "agent-3", task_id: "t1", reason: "stuck" },
    { type: "notice", message: "Heads up" },
    { type: "log_gap", first_seq: 4, last_seq: 9 },
    { type: "startup_checked", passed: true },
    { type: "conversation_reset", agent: "planner" },
  );

  expect(texts(shown)).toEqual([
    "error: agent-3: Boom",
    "error: Unread",
    "agent: agent-3: tests",
    "error: 🏳 agent-3 gave up: stuck",
    "verify: 📌 Heads up",
    "error: ⚠ Events 4–9 weren't saved",
    "verify: ✅ Startup check passed",
    "rule: planner reset",
  ]);
});

test("a failed startup check quotes the end of its output and the draft task added", () => {
  const output = Array.from({ length: 25 }, (_, index) => `line ${index + 1}`).join("\n");

  const [entry] = live(NO_CONVERSATION, {
    type: "startup_checked",
    passed: false,
    step: "Lint",
    output,
  }).entries;

  expect(entry?.kind).toBe("error");
  expect(entry?.text.split("\n").slice(0, 3)).toEqual([
    "❌ Startup check failed: Lint",
    "",
    "line 6",
  ]);
  expect(entry?.text).toContain("line 25\n\n📝 Added a draft task: Fix failing check: Lint.");
});

test("a failed startup check without its step or output still says it failed", () => {
  const [entry] = live(NO_CONVERSATION, { type: "startup_checked", passed: false }).entries;

  expect(entry?.text.startsWith("❌ Startup check failed: \n\n\n\n📝")).toBe(true);
});

const TASKS = [
  { id: "38", task: { prompt: "Add login" } },
  { id: "39", task: { prompt: "Fix login" }, fixes: "38" },
  { id: "40", task: { prompt: "Fix the fix" }, fixes: "39" },
  { id: "41", task: { prompt: "Orphan fix" }, fixes: "gone" },
];

test("a task's notes name it by its id and its steps by name", () => {
  const shown = viewed(
    snapshot(
      [
        { type: "task_started", task_id: "40" },
        { type: "task_started", task_id: "41" },
        { type: "task_started", task_id: "99" },
        { type: "verification_started", task_id: "40", step: 0 },
        { type: "verification_finished", task_id: "40", step: 0, result: "passed" },
        { type: "verification_finished", task_id: "40", step: 1, result: "failed" },
        { type: "verification_skipped", task_id: "40", reason: "no_changes" },
        { type: "task_merged", task_id: "40", result: "merged" },
        { type: "task_merged", task_id: "40", result: "conflict", detail: "README.md" },
        { type: "task_merged", task_id: "40", result: "blocked" },
      ],
      { tasks: TASKS, steps: [{ name: "Lint" }] },
    ),
  );

  expect(texts(shown)).toEqual([
    "user: Task 40: Fix the fix",
    "user: Task 41: Orphan fix",
    "user: Task 99",
    "verify: 🔍 Verifying: Lint…",
    "verify: ✅ Verification passed: Lint",
    "error: ❌ Verification failed: step 2",
    "verify: ⏩ Verification skipped: no files changed",
    "verify: ⇢ Merged into the base branch.",
    "verify: ⚠ Not merged (conflict): README.md",
    "verify: ⚠ Not merged (blocked): ",
  ]);
});

test("a task's header names the task it heads, and its other notes name none", () => {
  const shown = viewed(
    snapshot(
      [
        { type: "task_started", task_id: "38" },
        { type: "verification_skipped", task_id: "38", reason: "no_changes" },
      ],
      { tasks: TASKS },
    ),
  );

  expect(shown.entries.map((entry) => entry.task)).toEqual(["38", null]);
});

test("live changes to the tasks and steps rename later notes, but the log's leave them be", () => {
  const renamed = { id: "38", task: { prompt: "Add logout" } };
  const logged = viewed(
    snapshot(
      [
        { type: "tasks_changed", tasks: [] },
        { type: "task_started", task_id: "38" },
      ],
      {
        tasks: TASKS,
      },
    ),
  );

  const shown = live(
    logged,
    { type: "task_changed", task: renamed },
    { type: "verification_changed", steps: [{ name: "Types" }] },
    { type: "task_started", task_id: "38" },
    { type: "verification_started", task_id: "38", step: 0 },
    { type: "tasks_changed", tasks: [] },
    { type: "task_started", task_id: "38" },
  );

  expect(texts(shown)).toEqual([
    "user: Task 38: Add login",
    "user: Task 38: Add logout",
    "verify: 🔍 Verifying: Types…",
    "user: Task 38",
  ]);
});

test("a consultation's entry follows its place in line, and its answer comes after", () => {
  const asked = (position: number) => ({
    type: "consultation_asked",
    consultation: 7,
    asker: "planner",
    consultant: "architect",
    title: "Which store?",
    position,
  });
  const answered = {
    type: "consultation_answered",
    consultation: 7,
    asker: "planner",
    consultant: "architect",
    title: "Which store?",
    reply: "one\ntwo\nthree\nfour",
  };

  const shown = live(NO_CONVERSATION, asked(2), said("Meanwhile"), asked(1), answered, asked(3));

  expect(texts(shown)).toEqual([
    "agent: → Asked architect: Which store?",
    "assistant dim: Meanwhile",
    "agent: ↩ Architect's reply to 'Which store?' · 4 lines\none\ntwo\nthree",
    "agent: → Asked architect: Which store? (3rd in line)",
  ]);
  expect(shown.entries[0]?.parts).toEqual({
    part: "notice",
    words: "Asked architect: Which store?",
    status: null,
    tone: "plain",
  });
});

test("an interrupted consultation says why, and one without a title still shows", () => {
  const shown = live(NO_CONVERSATION, {
    type: "consultation_answered",
    consultation: 1,
    asker: "planner",
    consultant: "architect",
    reply: "",
    interrupted: "stopped",
  });

  expect(texts(shown)).toEqual(["agent: ↩ Architect's consultation '' was interrupted: stopped"]);
});

test("an event the conversation doesn't show leaves it the very same", () => {
  const shown = live(NO_CONVERSATION, said("Hi"));

  expect(
    applyToConversation(
      shown,
      { type: "reasoning_message", turn_id: "t1", text: "hm" },
      0,
      NO_LAYOUT,
    ),
  ).toBe(shown);
});

/** A call to `name` with `args` by `agent`, under the id `call`. */
const calling = (name: string, args: object, agent: string | null = null, call = "k1") => ({
  ...called(name, agent, call),
  arguments: args,
});

/** The output of the call `call` by `agent`, failed if `failed`. */
const output = (text: string, agent: string | null = null, call = "k1", failed = false) => ({
  type: "tool_call_finished",
  agent_id: agent,
  turn_id: "t1",
  call_id: call,
  output: text,
  is_error: failed,
});

test("a call runs behind its spinner, and its result turns that same entry", () => {
  const started = live(NO_CONVERSATION, calling("Read", { file_path: "src/x.py" }));
  const lines = Array.from({ length: 12 }, (_, index) => `line ${index}`).join("\n");

  const shown = live(started, output(lines));

  expect(texts(started)).toEqual(["tool: Read src/x.py"]);
  expect(started.entries[0]?.spinner).toBe(0);
  expect(texts(shown)).toEqual(["tool: → Read src/x.py ✓ 12 lines"]);
  expect(shown.entries[0]?.id).toBe(started.entries[0]?.id);
  expect(shown.entries[0]?.spinner).toBeNull();
});

test("a call's entry keeps its call as it stands, for the detail pane; others keep none", () => {
  const started = live(NO_CONVERSATION, calling("Read", { file_path: "src/x.py" }));

  const shown = live(started, output("one"), said("done"));

  expect(started.entries[0]?.call).toMatchObject({ status: "running", output: "" });
  expect(shown.entries[0]?.call).toMatchObject({ name: "Read", status: "passed", output: "one" });
  expect(shown.entries[1]?.call).toBeNull();
});

test("an agent's call turns its spinner after the agent's label", () => {
  const shown = live(NO_CONVERSATION, calling("Read", { file_path: "a.py" }, "agent-3"));

  expect(shown.entries[0]?.spinner).toBe("agent-3: ".length);
});

test("an edit counts its lines added and removed, a multi-edit sums them, a write adds", () => {
  const edit = { file_path: "a.py", old_string: "a", new_string: "a\nb\nc" };
  const edits = {
    file_path: "a.py",
    edits: [
      { old_string: "a", new_string: "b\nc" },
      { old_string: "x\ny\nz", new_string: "x" },
    ],
  };
  const content = Array.from({ length: 40 }, (_, index) => `${index}`).join("\n");

  const shown = live(
    NO_CONVERSATION,
    calling("Edit", edit, null, "e1"),
    output("ok", null, "e1"),
    calling("MultiEdit", edits, null, "e2"),
    output("ok", null, "e2"),
    calling("Write", { file_path: "b.py", content }, null, "e3"),
    output("ok", null, "e3"),
  );

  expect(texts(shown)).toEqual([
    "tool: → Edit a.py ✓ +2 −0",
    "tool: → MultiEdit a.py ✓ +2 −3",
    "tool: → Write b.py ✓ +40",
  ]);
});

test("a failed command shows its exit code as an error, and a search finding nothing 0 matches", () => {
  const shown = live(
    NO_CONVERSATION,
    calling("Bash", { command: "false" }, null, "b1"),
    output("Exit code 1", null, "b1", true),
    calling("Grep", { pattern: "nothing" }, null, "g1"),
    output("No matches found", null, "g1"),
  );

  expect(texts(shown)).toEqual([
    "error: → Bash false ✗ exit 1",
    "tool: → Grep nothing ✓ 0 matches",
  ]);
});

const asking = {
  type: "agent_request",
  agent_id: "agent-3",
  request_id: "r1",
  tool: "complete_task",
  arguments: { summary: "Add a flag" },
};

test("a request and its reply are one line, the reply's first line clipped and ticked", () => {
  const reply = {
    type: "agent_reply",
    agent_id: "agent-3",
    request_id: "r1",
    text: `${"y".repeat(100)}\nmore`,
  };

  const waiting = live(NO_CONVERSATION, asking);
  const shown = live(waiting, reply);

  expect(texts(waiting)).toEqual(["request: agent-3 → orbit complete_task Add a flag"]);
  expect(waiting.entries[0]?.spinner).toBe(0);
  expect(texts(shown)).toEqual([
    `request: agent-3 → orbit complete_task Add a flag ✓ ${"y".repeat(59)}…`,
  ]);
});

test("an agent exiting while it waits on orbit shows no reply, muted", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "crashed" };

  expect(texts(live(NO_CONVERSATION, asking, exited))[0]).toBe(
    "tool: agent-3 → orbit complete_task Add a flag ⊘ no reply",
  );
});

test("a turn's end leaves its requests to orbit and other agents' calls running", () => {
  const reply = { type: "agent_reply", agent_id: "agent-3", request_id: "r1", text: "ok" };
  const output = {
    type: "tool_call_finished",
    agent_id: "agent-4",
    turn_id: "t1",
    call_id: "k1",
    output: "out",
  };

  const shown = live(NO_CONVERSATION, asking, called("Read", "agent-4"), finished(), reply, output);

  expect(texts(shown)).toEqual([
    "request: agent-3 → orbit complete_task Add a flag ✓ ok",
    "tool: agent-4: → Read ✓ 1 line",
    "rule: agent-3 done",
  ]);
});

test("a snapshot's open calls run while their agents do, and the others have no result", () => {
  const shown = viewed(
    snapshot(
      [
        calling("Read", { file_path: "a.py" }, "agent-3"),
        asking,
        calling("Read", { file_path: "b.py" }, "agent-9"),
        calling("Read", { file_path: "c.py" }, null, "k2"),
      ],
      { agents: [{ agent_id: "agent-3", role: "coder", task_id: "1" }] },
    ),
  );

  expect(texts(shown)).toEqual([
    "tool: agent-3: Read a.py",
    "request: agent-3 → orbit complete_task Add a flag",
    "tool: agent-9: → Read b.py ⊘ no result",
    "tool: → Read c.py ⊘ no result",
  ]);
  expect(shown.entries.map((entry) => entry.spinner !== null)).toEqual([true, true, false, false]);
});

test("a snapshot runs its agents mid-turn, and live turns and calls follow who runs", () => {
  const shown = viewed(
    snapshot([], {
      busy: { planner: false },
      agents: [{ agent_id: "agent-3", role: "coder", task_id: "1" }],
    }),
  );

  const after = live(
    shown,
    { type: "turn_started", agent_id: "agent-4", turn_id: "t1" },
    calling("Bash", { command: "ls" }, "agent-4"),
    { type: "turn_finished", agent_id: "agent-3", turn_id: "t1", reason: "completed" },
  );

  expect(workingIn(shown)).toEqual([{ agent: "agent-3", since: 0, calls: [], requests: [] }]);
  expect(workingIn(after)).toEqual([
    {
      agent: "agent-4",
      since: 0,
      calls: [{ callId: "k1", summary: "Bash ls", since: 1000 }],
      requests: [],
    },
  ]);
});

test("a snapshot's open tool call of an agent mid-turn shows in the working row", () => {
  const shown = buildConversation(
    snapshot(
      [
        { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
        calling("Read", { file_path: "src/x.py" }, "agent-3"),
      ],
      { agents: [{ agent_id: "agent-3", role: "coder", task_id: "1" }] },
    ),
    5000,
    NO_CONVERSATION,
    NO_LAYOUT,
  );

  expect(workingIn(shown)).toEqual([
    {
      agent: "agent-3",
      since: 5000,
      calls: [{ callId: "k1", summary: "Read src/x.py", since: 5000 }],
      requests: [],
    },
  ]);
});

test("a snapshot runs only its agents mid-turn, whatever turns its transcript left open", () => {
  const shown = viewed(
    snapshot(
      [
        { type: "turn_started", agent_id: "agent-1", turn_id: "t1" },
        { type: "turn_started", agent_id: "agent-9", turn_id: "t1" },
        { type: "turn_started", agent_id: null, turn_id: "t1" },
      ],
      {
        busy: { planner: false },
        agents: [
          { agent_id: "agent-1", role: "planner", task_id: "" },
          { agent_id: "agent-3", role: "coder", task_id: "1" },
        ],
      },
    ),
  );

  expect(workingIn(shown).map((running) => running.agent)).toEqual(["agent-3"]);
});

test("a seeded turn gives way to its agent's next turn, and ends with it", () => {
  const shown = viewed(
    snapshot([], { agents: [{ agent_id: "agent-3", role: "coder", task_id: "1" }] }),
  );

  const started = live(
    shown,
    { type: "notice", message: "hi" },
    {
      type: "turn_started",
      agent_id: "agent-3",
      turn_id: "t2",
    },
  );
  const ended = live(shown, finished("agent-3", "t2"));

  expect(workingIn(started)).toEqual([{ agent: "agent-3", since: 1000, calls: [], requests: [] }]);
  expect(Object.keys(started.turns.started)).toHaveLength(1);
  expect(workingIn(ended)).toEqual([]);
});

test("a started turn runs until it finishes, or its agent exits", () => {
  const started = { type: "turn_started", agent_id: "agent-3", turn_id: "t1" };
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "finished" };

  expect(workingIn(live(NO_CONVERSATION, started))).toEqual([
    { agent: "agent-3", since: 0, calls: [], requests: [] },
  ]);
  expect(workingIn(live(NO_CONVERSATION, started, finished()))).toEqual([]);
  expect(workingIn(live(NO_CONVERSATION, started, called("Bash"), exited))).toEqual([]);
});

test("live tool calls show in the row until they finish, and a turn's end drops them", () => {
  const started = { type: "turn_started", agent_id: "agent-3", turn_id: "t1" };
  const running = live(NO_CONVERSATION, started, called("Bash"), called("Read", "agent-3", "k2"));
  const done = applyToConversation(
    running,
    { type: "tool_call_finished", agent_id: "agent-3", turn_id: "t1", call_id: "k1", output: "" },
    3000,
    NO_LAYOUT,
  );
  const restarted = live(NO_CONVERSATION, started, called("Bash"), finished(), started);

  expect(workingIn(running)[0]?.calls).toEqual([
    { callId: "k1", summary: "Bash {}", since: 1000 },
    { callId: "k2", summary: "Read {}", since: 2000 },
  ]);
  expect(workingIn(done)[0]?.calls).toEqual([{ callId: "k2", summary: "Read {}", since: 2000 }]);
  expect(workingIn(restarted)).toEqual([
    { agent: "agent-3", since: 3000, calls: [], requests: [] },
  ]);
});

test("calls by an agent with no running turn stay out of the row", () => {
  const shown = live(
    NO_CONVERSATION,
    { type: "turn_started", agent_id: "agent-2", turn_id: "t1" },
    called("Bash"),
  );

  expect(workingIn(shown)).toEqual([{ agent: "agent-2", since: 0, calls: [], requests: [] }]);
});

test("a restarted turn moves to the row's end", () => {
  const turn = (agent: string) => ({ type: "turn_started", agent_id: agent, turn_id: "t" });

  const shown = live(NO_CONVERSATION, turn("agent-2"), turn("agent-3"), turn("agent-2"));

  expect(workingIn(shown).map((running) => running.agent)).toEqual(["agent-3", "agent-2"]);
});

test("a turn's rule without usage is timed from its start", () => {
  const shown = live(
    NO_CONVERSATION,
    { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "1" },
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    { type: "notice", message: "a second later" },
    { ...finished(), reason: "cancelled" },
  );

  expect(texts(shown).at(-1)).toBe("rule: agent-3 stopped · 2s");
});

test("each snapshot shows a generation after the conversation it replaces, which live events keep", () => {
  const first = viewed(snapshot([said("one")]));
  const followed = live(first, said("two"));

  const second = buildConversation(snapshot([said("three")]), 0, followed, NO_LAYOUT);

  expect([first.generation, followed.generation, second.generation]).toEqual([1, 1, 2]);
});

const openTurn = (agent: string | null = "agent-3", turn = "t1") => ({
  type: "turn_started",
  agent_id: agent,
  turn_id: turn,
});

test("an agent's turn left open gives way to its next turn, and ends with it", () => {
  const running = live(NO_CONVERSATION, openTurn("agent-3", "t1"), openTurn("agent-3", "t2"));

  expect(workingIn(running)).toEqual([{ agent: "agent-3", since: 1000, calls: [], requests: [] }]);
  expect(workingIn(live(running, finished("agent-3", "t2")))).toEqual([]);
});

test("a turn left open without an agent gives way to its next turn too", () => {
  const shown = live(
    NO_CONVERSATION,
    openTurn(null, "t1"),
    openTurn(null, "t2"),
    finished(null, "t2"),
  );

  expect(workingIn(shown)).toEqual([]);
});

test("an agent starting a turn leaves another agent's open turn running", () => {
  const shown = live(NO_CONVERSATION, openTurn("agent-4", "t1"), openTurn("agent-3", "t1"));

  expect(workingIn(shown).map((running) => running.agent)).toEqual(["agent-4", "agent-3"]);
});

test("an agent's next turn ends the tool calls its turn left open, as unfinished", () => {
  const shown = live(
    NO_CONVERSATION,
    openTurn("agent-3", "t1"),
    called("Bash"),
    openTurn("agent-3", "t2"),
  );

  expect(workingIn(shown)).toEqual([{ agent: "agent-3", since: 2000, calls: [], requests: [] }]);
  expect(texts(shown)).toEqual(["tool: agent-3: → Bash ⊘ no result"]);
  expect(shown.entries.map((entry) => entry.spinner)).toEqual([null]);
});

test("a call an agent's next turn makes is its only running call", () => {
  const shown = live(
    NO_CONVERSATION,
    openTurn("agent-3", "t1"),
    called("Bash"),
    openTurn("agent-3", "t2"),
    called("Read", "agent-3", "k2", "t2"),
  );

  expect(workingIn(shown)[0]?.calls).toEqual([{ callId: "k2", summary: "Read {}", since: 3000 }]);
});

test("a turn left open without an agent has its tool calls ended by its next turn", () => {
  const shown = live(
    NO_CONVERSATION,
    openTurn(null, "t1"),
    called("Bash", null),
    openTurn(null, "t2"),
  );

  expect(workingIn(shown)).toEqual([{ agent: null, since: 2000, calls: [], requests: [] }]);
  expect(texts(shown)).toEqual(["tool: → Bash ⊘ no result"]);
});

test("an agent starting a turn leaves another agent's running call and its own requests", () => {
  const request = {
    type: "agent_request",
    agent_id: "agent-3",
    request_id: "r1",
    tool: "complete_task",
    arguments: {},
  };

  const shown = live(
    NO_CONVERSATION,
    openTurn("agent-4", "t1"),
    called("Bash", "agent-4"),
    request,
    openTurn("agent-3", "t1"),
  );

  expect(workingIn(shown)[0]?.calls).toEqual([{ callId: "k1", summary: "Bash {}", since: 1000 }]);
  expect(Object.keys(shown.calls)).toHaveLength(2);
});

test("earlier events go above the entries, as they were shown, under ids not yet taken", () => {
  const shown = viewed(snapshot([said("Now", null), called("Bash")]));

  const paged = conversationWithEarlier(
    shown,
    transcript(
      { type: "message_sent", agent: "planner", command_id: "c1", text: "Then" },
      said("Before"),
    ),
    0,
    NO_LAYOUT,
  );

  expect(texts(paged)).toEqual([
    "prompt: Then",
    "assistant dim: Before",
    "assistant dim: Now",
    "tool: agent-3: → Bash ⊘ no result",
  ]);
  expect(paged.entries.map((entry) => entry.id)).toEqual([3, 4, 1, 2]);
  expect(paged.nextId).toBe(5);
  expect(paged.turns).toBe(shown.turns);
  expect(paged.calls).toBe(shown.calls);
});

test("an earlier call still open shows as having no result, its result shown already", () => {
  const shown = viewed(snapshot([said("Now")]));

  const paged = conversationWithEarlier(shown, transcript(called("Read")), 0, NO_LAYOUT);

  expect(texts(paged)[0]).toBe("tool: agent-3: → Read ⊘ no result");
  expect(paged.entries[0]?.action).toBe("inspect");
});

/** The conversation of a Snapshot mid-turn after a call, with a page holding that turn's start. */
function pagedMidTurn(): Conversation {
  const started = { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "t" };
  const shown = viewed(
    snapshot([called("Read", "agent-3", "k1", "u1"), said("later", "agent-3", "u1")], {
      agents: [{ agent_id: "agent-3", role: "coder", task_id: "t" }],
    }),
  );
  return conversationWithEarlier(
    shown,
    transcript(started, said("early", "agent-3", "u1")),
    0,
    NO_LAYOUT,
  );
}

test("a turn's end after paging back brightens its answer, not a paged message of its turn", () => {
  const shown = live(pagedMidTurn(), finished("agent-3", "u1"));

  expect(texts(shown).slice(0, 4)).toEqual([
    "agent: ▶ agent-3 (coder) started",
    "assistant dim: early",
    "tool: agent-3: → Read ⊘ no result",
    "assistant: later",
  ]);
});

test("an exit mid-turn after paging back brightens its answer, not a paged message of its turn", () => {
  const exited = { type: "agent_exited", agent_id: "agent-3", reason: "killed" };

  const shown = live(pagedMidTurn(), exited);

  expect(texts(shown).filter((text) => text.includes("early") || text.includes("later"))).toEqual([
    "assistant dim: early",
    "assistant: later",
  ]);
});

test("a snapshot's spending is the session's saved usage, not its transcript's turns", () => {
  const shown = viewed(
    snapshot([finished("agent-3", "t1", { usage: { cost_usd: 0.5 } })], {
      session: { id: "s1", name: "today", usage: { cost_usd: 1 } },
    }),
  );

  expect(shown.spent).toEqual({ cost_usd: 1 });
});

test("earlier events leave the spending as it was", () => {
  const shown = live(NO_CONVERSATION, finished("agent-3", "t2", { usage: { cost_usd: 1 } }));
  const earlier = transcript(finished("agent-3", "t1", { usage: { cost_usd: 0.5 } }));

  expect(conversationWithEarlier(shown, earlier, 0, NO_LAYOUT).spent).toBe(shown.spent);
});
