/** The conversation window: its title, and its entries as each kind draws them. */

import { fireEvent, render, screen, within } from "@testing-library/react";
import type { TaskState, ToolCallHeld } from "../protocol";
import type { Entry } from "../state/conversation";
import { type Browsing, NO_BROWSING } from "../view/browsing";
import { ALL_TAB, type Tab } from "../view/tabs";
import { readCallResult, type ToolCall } from "../view/toolCalls";
import { type EntryKind, type Shown, showNotice } from "../view/transcript";
import type { Working } from "../view/working";
import { Conversation } from "./Conversation";
import type { Decision } from "./DecisionCard";
import { Markdown } from "./Markdown";

// Markdown as it is, wrapped in a spy so tests can count which texts each render parsed.
vi.mock("./Markdown", async (importActual) => {
  const actual = await importActual<typeof import("./Markdown")>();
  return { Markdown: vi.fn(actual.Markdown) };
});

// The call words as they are, wrapped in a spy so tests can count which call lines each render drew.
vi.mock("../view/toolCalls", async (importActual) => {
  const actual = await importActual<typeof import("../view/toolCalls")>();
  return { ...actual, readCallResult: vi.fn(actual.readCallResult) };
});

/** The texts `Markdown` rendered since the spy was last cleared, in order. */
function markdownRendered(): string[] {
  return vi.mocked(Markdown).mock.calls.map(([props]) => props.text);
}

/** An entry of `kind` showing `text`, under `id`, with `fields` set. */
function entry(id: number, kind: EntryKind, text: string, fields: Partial<Entry> = {}): Entry {
  return {
    id,
    seq: null,
    kind,
    text,
    parts: null,
    agent: null,
    turn: null,
    scope: "all",
    speaker: null,
    spinner: null,
    action: "toggle",
    call: null,
    tab: null,
    task: null,
    ...fields,
  };
}

/** An entry as an entry maker shows it, `shown`, under `id`, with `fields` set. */
function made(id: number, shown: Shown, fields: Partial<Entry> = {}): Entry {
  return entry(id, shown.kind, shown.text, { parts: shown.parts, ...fields });
}

/** The coder's tab, beside All. */
const CODER_TAB: Tab = { ...ALL_TAB, key: "coder", name: "coder" };

/** The conversation window showing `entries`. */
function shown(...entries: Entry[]) {
  return render(<Conversation name="today" entries={entries} />);
}

/** The entries' list items, in order. */
function items(): HTMLElement[] {
  return within(screen.getByRole("list")).getAllByRole("listitem");
}

test("the conversation window is titled with the session's name", () => {
  shown();

  expect(screen.getByRole("region", { name: "Conversation — today" })).toBeTruthy();
});

test("a message renders as markdown: a heading, highlighted code and a table", () => {
  const text =
    "# Title\n\n```python\ndef f():\n    return 1\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |";

  shown(entry(1, "assistant", text));

  expect(screen.getByRole("heading", { level: 1, name: "Title" })).toBeTruthy();
  const code = document.querySelector("pre code");
  expect(code?.className).toContain("hljs");
  expect(code?.querySelector(".hljs-keyword")?.textContent).toBe("def");
  expect(screen.getByRole("table")).toBeTruthy();
});

test("a link opens in a new tab, cut off from the page", () => {
  shown(entry(1, "assistant", "See [the docs](https://example.com/docs)."));

  const link = screen.getByRole("link", { name: "the docs" });
  expect(link.getAttribute("href")).toBe("https://example.com/docs");
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
});

test("a javascript: link isn't a live link, and raw HTML shows as text", () => {
  shown(entry(1, "assistant", "[click](javascript:alert(1)) and <b>bold</b>\n\n<div>block</div>"));

  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByText("click")).toBeTruthy();
  expect(document.querySelector(".markdown b")).toBeNull();
  expect(items()[0]?.textContent).toContain("<b>bold</b>");
  expect(items()[0]?.textContent).toContain("<div>block</div>");
});

test("an image shows as its alt text and is never loaded", () => {
  shown(
    entry(
      1,
      "assistant",
      "Look: ![x](https://example.com/a.png) and ![](https://example.com/b.png)",
    ),
  );

  expect(document.querySelector("img")).toBeNull();
  expect(items()[0]?.querySelector(".markdown")?.textContent).toBe("Look: x and ");
});

test("an empty message and malformed markdown render without error", () => {
  shown(entry(1, "assistant", ""), entry(2, "assistant", "**open [link( ```"));

  expect(items()).toHaveLength(2);
  expect(items()[1]?.textContent).toContain("**open [link(");
});

test("the user's prompt shows as a bubble, as markdown, with no marker", () => {
  shown(entry(1, "prompt", "Do **this**"));

  const prompt = items()[0] as HTMLElement;
  expect(prompt.className).toBe("user-msg");
  expect((prompt.firstElementChild as HTMLElement).className).toBe("bubble");
  expect(prompt.textContent).toBe("Do this");
  expect(within(prompt).getByText("this").tagName).toBe("STRONG");
});

test("a prompt of more than 15 lines starts collapsed, a click on it marking and toggling it", () => {
  const text = Array.from({ length: 16 }, (_, index) => `line ${index + 1}`).join("\n");
  const onMark = vi.fn();
  const onToggle = vi.fn();
  render(
    <Conversation
      name="today"
      entries={[entry(1, "prompt", text)]}
      onMark={onMark}
      onToggle={onToggle}
    />,
  );

  const collapsed = screen.getByRole("button", { expanded: false });
  expect(collapsed.textContent).toBe("line 1 (+15 lines)");
  expect(collapsed.querySelector("svg")).not.toBeNull();
  expect(screen.queryByText(/line 16/)).toBeNull();

  fireEvent.click(collapsed);

  expect(onToggle).toHaveBeenCalledWith(1);
  expect(onMark).toHaveBeenCalledWith(1);
});

test("a long prompt expanded shows every line behind its marker", () => {
  const text = Array.from({ length: 16 }, (_, index) => `line ${index + 1}`).join("\n");
  const browsing = { ...NO_BROWSING, collapses: new Map([[1, "expanded" as const]]) };

  render(<Conversation name="today" entries={[entry(1, "prompt", text)]} browsing={browsing} />);

  expect(screen.getByRole("button", { name: "Collapse", expanded: true })).toBeTruthy();
  expect(screen.getByText(/line 16/)).toBeTruthy();
});

test("a prompt of 15 lines starts expanded", () => {
  const text = Array.from({ length: 15 }, (_, index) => `line ${index + 1}`).join("\n");
  shown(entry(1, "prompt", text));

  expect(screen.getByRole("button", { name: "Collapse", expanded: true })).toBeTruthy();
  expect(screen.getByText(/line 15/)).toBeTruthy();
});

/** The heading over each entry shown, `null` where it has none. */
function readHeadings(): (string | null)[] {
  return items().map((item) => item.querySelector(".entry-name")?.firstChild?.textContent ?? null);
}

test("messages are headed by their speaker only when it changes, the planner's as Planner", () => {
  render(
    <Conversation
      name="today"
      entries={[
        entry(1, "assistant", "one", { agent: "agent-3", speaker: "agent-3" }),
        entry(2, "assistant", "two", { agent: "agent-3", speaker: "agent-3" }),
        entry(3, "assistant", "three", { agent: "agent-4", speaker: "agent-4" }),
        entry(4, "assistant", "plan", { agent: "agent-1" }),
      ]}
      roles={{ "agent-3": "coder", "agent-4": "reviewer", "agent-1": "planner" }}
    />,
  );

  expect(readHeadings()).toEqual(["agent-3", null, "agent-4", "Planner"]);
  const tags = items().map((item) => item.querySelector(".role-tag")?.textContent ?? null);
  expect(tags).toEqual(["coder", null, "reviewer", null]);
  const avatars = items().map(
    (item) => item.querySelector(".avatar")?.getAttribute("data-initial") ?? null,
  );
  expect(avatars).toEqual(["C", null, "R", "P"]);
  expect(items()[0]?.querySelector<HTMLElement>(".avatar")?.style.background).toMatch(
    /^var\(--role-[1-6]\)$/,
  );
});

test("speakers are headed by who spoke before them within the tab shown", () => {
  const entries = [
    entry(1, "assistant", "a", { agent: "agent-1", speaker: "agent-1", tab: "coder" }),
    entry(2, "assistant", "b", { agent: "agent-2", speaker: "agent-2", tab: "checker" }),
    entry(3, "assistant", "c", { agent: "agent-1", speaker: "agent-1", tab: "coder" }),
  ];
  const tabs = [ALL_TAB, CODER_TAB];
  const view = render(<Conversation name="today" entries={entries} tabs={tabs} />);
  expect(readHeadings()).toEqual(["agent-1", "agent-2", "agent-1"]);

  view.rerender(<Conversation name="today" entries={entries} tabs={tabs} active="coder" />);

  expect(readHeadings()).toEqual(["agent-1", null]);
});

/** The parts of an agent's crashed rule. */
const RULE_CRASHED = { part: "rule", words: "agent-3 crashed", tokens: null } as const;

test("entries are drawn by their kinds: a dim message, an error, a rule and output", () => {
  shown(
    entry(1, "assistant", "hmm", { turn: "t1" }),
    made(2, showNotice("error", "Boom")),
    entry(3, "error_rule", "agent-3 crashed", { parts: RULE_CRASHED }),
    entry(4, "rule", "done", { parts: { part: "rule", words: "done", tokens: null } }),
    entry(5, "tool", "agent-3: Read src/x.py"),
  );

  expect(items().map((item) => item.className)).toEqual([
    "entry dim",
    "notice error",
    "rule error",
    "rule",
    "output",
  ]);
  expect(items().map((item) => item.textContent)).toEqual([
    "Plannerhmm",
    "Boom",
    "agent-3 crashed",
    "done",
    "agent-3: Read src/x.py",
  ]);
});

/** The parts of task 8's header. */
const HEADER = { part: "header", title: "Wire the limiter" } as const;

const RUNNING_TASK = {
  id: "8",
  status: "running",
  task: { prompt: "Wire the limiter", role: "coder" },
} as TaskState;

test("a task's header is a card showing where its task stands, its id, title and role", () => {
  render(
    <Conversation
      name="today"
      entries={[entry(1, "user", "Task 8: Wire the limiter", { task: "8", parts: HEADER })]}
      tasks={[RUNNING_TASK]}
    />,
  );

  const card = items()[0] as HTMLElement;
  expect(card.className).toBe("task-card");
  expect(within(card).getByRole("img", { name: "running" }).className).toBe("status running");
  expect(card.querySelector(".id")?.textContent).toBe("Task 8");
  expect(card.querySelector(".title")?.textContent).toBe("Wire the limiter");
  expect(card.querySelector(".role-tag")?.textContent).toBe("coder");
});

test("a task's header follows its task's status as the list changes", () => {
  const entries = [entry(1, "user", "Task 8: Wire the limiter", { task: "8", parts: HEADER })];
  const view = render(<Conversation name="today" entries={entries} tasks={[RUNNING_TASK]} />);

  view.rerender(
    <Conversation
      name="today"
      entries={entries}
      tasks={[{ ...RUNNING_TASK, status: "completed" }]}
    />,
  );

  expect(
    within(items()[0] as HTMLElement)
      .getByRole("img")
      .getAttribute("aria-label"),
  ).toBe("done");
});

test("a task's header the list doesn't hold shows its id alone, with no status", () => {
  const header = entry(1, "user", "Task 9", { task: "9", parts: { part: "header", title: "" } });
  render(<Conversation name="today" entries={[header]} />);

  expect(items()[0]?.textContent).toBe("Task 9");
  expect(screen.queryByRole("img")).toBeNull();
});

test("a verification result is a notice with a status icon in place of its emoji", () => {
  shown(
    made(1, showNotice("verify", "Verification passed: Lint", { glyph: "✅", status: "passed" })),
    made(2, showNotice("verify", "Heads up", { glyph: "📌" })),
  );

  const [passed, noted] = items() as [HTMLElement, HTMLElement];
  expect(passed.className).toBe("notice");
  expect(within(passed).getByRole("img", { name: "done" })).toBeTruthy();
  expect(passed.textContent).toBe("Verification passed: Lint");
  expect(noted.textContent).toBe("Heads up");
  expect(within(noted).queryByRole("img")).toBeNull();
});

test("a turn's rule sets its tokens apart, in monospace", () => {
  const parts = { part: "rule", words: "agent-3 done · 1m12s", tokens: "↑1.2M ↓8k" } as const;
  shown(entry(1, "rule", "agent-3 done · 1m12s · ↑1.2M ↓8k", { parts }));

  expect(items()[0]?.querySelector("span")?.textContent).toBe("agent-3 done · 1m12s");
  expect(items()[0]?.querySelector(".mono")?.textContent).toBe("↑1.2M ↓8k");
});

/** Give `list` the scroll sizes of a list `scrollHeight` tall showing `clientHeight` of it. */
function sized(list: HTMLElement, clientHeight: number, scrollHeight: number): void {
  Object.defineProperty(list, "clientHeight", { configurable: true, value: clientHeight });
  Object.defineProperty(list, "scrollHeight", { configurable: true, value: scrollHeight });
}

test("it follows the latest output unless scrolled up, and again once back at the bottom", () => {
  const first = entry(1, "assistant", "one");
  const view = shown(first);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  const more = (...entries: Entry[]) =>
    view.rerender(<Conversation name="today" entries={[first, ...entries]} />);

  more(entry(2, "assistant", "two"));
  expect(list.scrollTop).toBe(1000);

  list.scrollTop = 200;
  fireEvent.scroll(list);
  more(entry(2, "assistant", "two"), entry(3, "assistant", "three"));
  expect(list.scrollTop).toBe(200);

  list.scrollTop = 900;
  fireEvent.scroll(list);
  sized(list, 100, 1200);
  more(entry(2, "assistant", "two"), entry(3, "assistant", "three"), entry(4, "assistant", "four"));
  expect(list.scrollTop).toBe(1200);
});

const running: Working = [{ agent: null, since: 0, calls: [], requests: [] }];

/** An agent's call held for approval, as numbered `call`. */
function holdCall(call: number): ToolCallHeld {
  return {
    type: "tool_call_held",
    call,
    agent_id: "agent-1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: { title: "Flaky test" },
  };
}

/** The card asking about held call 1, with `waiting` more after it, deciding and placing nothing. */
function askDecision(waiting: number): Decision {
  return { request: holdCall(1), waiting, onDecide: () => {}, onPlace: () => () => {} };
}

test("a held request's card arriving while following scrolls the timeline to show it", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);

  sized(list, 100, 1200);
  view.rerender(<Conversation name="today" entries={entries} decision={askDecision(0)} />);

  expect(list.scrollTop).toBe(1200);
});

test("a held request's card arriving leaves the timeline where it was once scrolled up", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 200;
  fireEvent.scroll(list);

  sized(list, 100, 1200);
  view.rerender(<Conversation name="today" entries={entries} decision={askDecision(0)} />);

  expect(list.scrollTop).toBe(200);
});

test("a held request's card ends the timeline, saying how many more wait", () => {
  render(
    <Conversation
      name="today"
      entries={[entry(1, "assistant", "one")]}
      decision={askDecision(2)}
    />,
  );

  expect(items()).toHaveLength(2);
  expect(items()[1]?.querySelector(".decision")).not.toBeNull();
  expect(items()[1]?.querySelector(".more")?.textContent).toBe("+2 more");
});

test("a held request's card alone says nothing of more waiting", () => {
  render(<Conversation name="today" entries={[]} decision={askDecision(0)} />);

  expect(items()[0]?.querySelector(".decision")).not.toBeNull();
  expect(items()[0]?.querySelector(".more")).toBeNull();
});

test("the All tab counts the request a card asks about and those waiting after it", () => {
  render(
    <Conversation
      name="today"
      entries={[]}
      tabs={[ALL_TAB, CODER_TAB]}
      decision={askDecision(2)}
    />,
  );

  expect(screen.getByRole("tab", { name: /All/ }).querySelector(".count")?.textContent).toBe("3");
  expect(screen.getByRole("tab", { name: "coder" }).querySelector(".count")).toBeNull();
});

test("the working row appearing keeps the timeline at the bottom while following", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 900;
  fireEvent.scroll(list);

  sized(list, 80, 1000);
  view.rerender(<Conversation name="today" entries={entries} working={running} />);

  expect(list.scrollTop).toBe(1000);
});

test("the working row appearing leaves the timeline where it was once scrolled up", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 200;
  fireEvent.scroll(list);

  sized(list, 80, 1000);
  view.rerender(<Conversation name="today" entries={entries} working={running} />);

  expect(list.scrollTop).toBe(200);
});

test("appending an entry renders only the new entry, not those already shown", () => {
  const first = entry(1, "assistant", "one");
  const second = entry(2, "assistant", "two");
  const view = shown(first, second);
  vi.mocked(Markdown).mockClear();

  view.rerender(
    <Conversation name="today" entries={[first, second, entry(3, "assistant", "three")]} />,
  );

  expect(markdownRendered()).toEqual(["three"]);
  expect(items()).toHaveLength(3);
});

test("an entry replaced when its turn ends renders again, bright", () => {
  const first = entry(1, "assistant", "one");
  const thinking = entry(2, "assistant", "hmm", { turn: "t1" });
  const view = shown(first, thinking);
  vi.mocked(Markdown).mockClear();

  view.rerender(<Conversation name="today" entries={[first, { ...thinking, turn: null }]} />);

  expect(markdownRendered()).toEqual(["hmm"]);
  expect(items().map((item) => item.className)).toEqual(["entry", "entry"]);
});

test("a tab clicked with nothing listening changes nothing", () => {
  const tabs = [ALL_TAB];
  render(<Conversation name="today" entries={[]} tabs={tabs} />);

  fireEvent.click(screen.getByRole("tab", { name: "All" }));

  expect(screen.getByRole("tab", { selected: true }).textContent).toBe("All");
});

test("the strip draws pills: a live dot, an unread dot, separators and temporary tabs", () => {
  const tabs: Tab[] = [
    ALL_TAB,
    { ...CODER_TAB, activity: "running", seen: "unread" },
    { ...ALL_TAB, key: "tab:review", name: "review", group: "trigger" },
    { ...ALL_TAB, key: "agent-9", name: "checker", group: "temporary" },
  ];
  render(<Conversation name="today" entries={[]} tabs={tabs} />);

  const strip = screen.getByRole("tablist");
  const pieces = [...strip.children].map((child) =>
    child.classList.contains("tab-sep") ? "|" : (child.textContent ?? ""),
  );
  expect(pieces).toEqual(["All", "coder", "|", "review", "|", "checker"]);
  const coder = screen.getByRole("tab", { name: "coder" });
  expect(coder.querySelector(".live")).not.toBeNull();
  expect(coder.querySelector(".unread")).not.toBeNull();
  expect(coder.title).toBe("coder: at work, unread output");
  expect(screen.getByRole("tab", { name: "All" }).hasAttribute("title")).toBe(false);
  expect(screen.getByRole("tab", { name: "checker" }).className).toBe("tab temporary");
  expect(screen.getByRole("tab", { name: "review" }).className).toBe("tab trigger");
  expect(coder.className).toBe("tab role");
});

test("the planner's tab carries its avatar, its name left as it is", () => {
  const planner: Tab = { ...ALL_TAB, key: "planner", name: "planner" };
  render(<Conversation name="today" entries={[]} tabs={[ALL_TAB, planner, CODER_TAB]} />);

  const tab = screen.getByRole("tab", { name: "planner" });
  expect(tab.textContent).toBe("planner");
  expect(tab.querySelector(".avatar")?.getAttribute("data-initial")).toBe("P");
  expect(screen.getByRole("tab", { name: "coder" }).querySelector(".avatar")).toBeNull();
});

/** Browsing that marks the entry `id` of All, active. */
function marking(id: number): Browsing {
  return { ...NO_BROWSING, focus: "active", marks: new Map([[null, id]]) };
}

test("the marked entry is the current one, with no gutter marker, and no other is", () => {
  render(
    <Conversation
      name="today"
      entries={[entry(1, "assistant", "one"), entry(2, "assistant", "two")]}
      browsing={marking(2)}
    />,
  );

  const [first, second] = items() as [HTMLElement, HTMLElement];
  expect(first.getAttribute("aria-current")).toBeNull();
  expect(second.getAttribute("aria-current")).toBe("true");
  expect(second.textContent).not.toContain("▌");
});

test("an entry of several lines collapses to its first line and a count, and a one-line entry has no caret", () => {
  const long = entry(1, "error", "first\ntwo\nthree\nfour\nfive");
  const short = entry(2, "error", "alone");
  const view = render(<Conversation name="today" entries={[long, short]} />);
  expect(
    within(items()[0] as HTMLElement)
      .getByRole("button")
      .getAttribute("aria-label"),
  ).toBe("Collapse");
  expect(within(items()[1] as HTMLElement).queryByRole("button")).toBeNull();

  const browsing = { ...NO_BROWSING, collapses: new Map([[1, "collapsed" as const]]) };
  view.rerender(<Conversation name="today" entries={[long, short]} browsing={browsing} />);

  expect(items()[0]?.textContent).toBe("first (+4 lines)");
});

test("a tool call of several lines has no collapse marker, as it's inspected", () => {
  shown(entry(1, "tool", "→ Bash\nmore", { action: "inspect" }));

  expect(screen.queryByRole("button")).toBeNull();
});

test("the paging's note shows above the timeline", () => {
  render(<Conversation name="today" entries={[]} note="Loading earlier messages…" />);

  expect(screen.getByRole("status").textContent).toBe("Loading earlier messages…");
});

test("a click on the window selects it, and the window selected is outlined", () => {
  const onSelect = vi.fn();
  const view = render(<Conversation name="today" entries={[]} onSelect={onSelect} />);
  const region = screen.getByRole("region");
  expect(region.className).toBe("conversation");

  fireEvent.click(region);
  view.rerender(<Conversation name="today" entries={[]} selected={true} />);

  expect(onSelect).toHaveBeenCalledOnce();
  expect(region.className).toBe("conversation selected");
});

test("a click outside any entry marks nothing", () => {
  const onMark = vi.fn();
  render(<Conversation name="today" entries={[entry(1, "assistant", "one")]} onMark={onMark} />);

  fireEvent.click(screen.getByRole("list"));

  expect(onMark).not.toHaveBeenCalled();
});

test("while a mark is held new output leaves the view be, and once let go it follows again", () => {
  const first = entry(1, "assistant", "one");
  const view = render(<Conversation name="today" entries={[first]} browsing={marking(1)} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 300;

  view.rerender(
    <Conversation
      name="today"
      entries={[first, entry(2, "assistant", "two")]}
      browsing={marking(1)}
    />,
  );
  expect(list.scrollTop).toBe(300);

  view.rerender(<Conversation name="today" entries={[first, entry(2, "assistant", "two")]} />);
  expect(list.scrollTop).toBe(1000);
});

test("letting go of a mark follows again even where the tab was scrolled up", () => {
  const first = entry(1, "assistant", "one");
  const view = render(<Conversation name="today" entries={[first]} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 200;
  fireEvent.scroll(list);
  view.rerender(<Conversation name="today" entries={[first]} browsing={marking(1)} />);

  view.rerender(<Conversation name="today" entries={[first]} />);

  expect(list.scrollTop).toBe(1000);
});

/** Place `item` `top` pixels down its list, `height` tall. */
function placed(item: HTMLElement, top: number, height: number): void {
  Object.defineProperty(item, "offsetTop", { configurable: true, value: top });
  Object.defineProperty(item, "offsetHeight", { configurable: true, value: height });
}

test("moving the mark scrolls just enough to bring its entry into view", () => {
  const entries = [entry(1, "assistant", "one"), entry(2, "assistant", "two")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  const [first, second] = items() as [HTMLElement, HTMLElement];
  placed(first, 400, 50);
  placed(second, 950, 50);

  view.rerender(<Conversation name="today" entries={entries} browsing={marking(2)} />);
  expect(list.scrollTop).toBe(900);

  view.rerender(<Conversation name="today" entries={entries} browsing={marking(1)} />);
  expect(list.scrollTop).toBe(400);
});

test("a mark on an entry the tab doesn't show scrolls nowhere", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(<Conversation name="today" entries={entries} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 300;

  view.rerender(<Conversation name="today" entries={entries} browsing={marking(9)} />);

  expect(list.scrollTop).toBe(300);
});

test("the user scrolling to the top asks for earlier entries, the timeline's own scrolling doesn't", () => {
  const onTop = vi.fn();
  render(<Conversation name="today" entries={[entry(1, "assistant", "one")]} onTop={onTop} />);
  const list = screen.getByRole("list");

  fireEvent.scroll(list);
  expect(onTop).not.toHaveBeenCalled();

  list.scrollTop = 0;
  fireEvent.scroll(list);
  expect(onTop).toHaveBeenCalledOnce();
});

/** The conversation window showing three entries as `browsing` says, its list and last item. */
function anchored(browsing: Browsing = NO_BROWSING) {
  const entries = [1, 2, 3].map((id) => entry(id, "assistant", `entry ${id}`));
  const view = render(<Conversation name="today" entries={entries} browsing={browsing} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  const last = items()[2] as HTMLElement;
  return { view, list, last, entries };
}

test("entries dropped from the top move the view up by as much as they took, once scrolled up", () => {
  const { view, list, last, entries } = anchored();
  list.scrollTop = 200;
  fireEvent.scroll(list);
  placed(last, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} />);
  expect(list.scrollTop).toBe(200);

  placed(last, 450, 50);
  view.rerender(
    <Conversation name="today" entries={[...entries.slice(1), entry(4, "assistant", "entry 4")]} />,
  );

  expect(list.scrollTop).toBe(150);
});

test("entries dropped from the top move the view up while a mark is held too", () => {
  const { view, list, last, entries } = anchored(marking(3));
  list.scrollTop = 300;
  placed(last, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} browsing={marking(3)} />);

  placed(last, 420, 50);
  view.rerender(<Conversation name="today" entries={entries.slice(1)} browsing={marking(3)} />);

  expect(list.scrollTop).toBe(220);
});

test("entries dropped from the top leave a timeline following the latest output at the bottom", () => {
  const { view, list, last, entries } = anchored();
  placed(last, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} />);

  placed(last, 450, 50);
  view.rerender(<Conversation name="today" entries={entries.slice(1)} />);

  expect(list.scrollTop).toBe(1000);
});

test("entries added above, as a page of history, leave a scrolled-up view where it was", () => {
  const { view, list, last, entries } = anchored();
  list.scrollTop = 200;
  fireEvent.scroll(list);
  placed(last, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} />);

  placed(last, 700, 50);
  view.rerender(
    <Conversation name="today" entries={[entry(9, "assistant", "early"), ...entries]} />,
  );

  expect(list.scrollTop).toBe(200);
});

test("entries dropped from the top as another tab is shown leave that tab's place be", () => {
  const entries = [1, 2, 3].map((id) => entry(id, "assistant", `entry ${id}`, { tab: "coder" }));
  const tabs = [ALL_TAB, CODER_TAB];
  const view = render(<Conversation name="today" entries={entries} tabs={tabs} active="coder" />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 200;
  fireEvent.scroll(list);
  placed(items()[2] as HTMLElement, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} tabs={tabs} active="coder" />);
  placed(items()[1] as HTMLElement, 450, 50);

  view.rerender(<Conversation name="today" entries={entries.slice(1)} tabs={tabs} />);

  expect(list.scrollTop).toBe(1000);
});

test("entries dropped from the top along with the last one shown leave the view where it was", () => {
  const { view, list, last, entries } = anchored();
  list.scrollTop = 200;
  fireEvent.scroll(list);
  placed(last, 500, 50);
  view.rerender(<Conversation name="today" entries={[...entries]} />);

  view.rerender(<Conversation name="today" entries={[entry(4, "assistant", "entry 4")]} />);

  expect(list.scrollTop).toBe(200);
});

test("a mark held on an empty timeline measures nothing, and entries coming later scroll nowhere", () => {
  const view = render(<Conversation name="today" entries={[]} browsing={marking(1)} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 300;

  view.rerender(
    <Conversation name="today" entries={[entry(2, "assistant", "two")]} browsing={marking(1)} />,
  );

  expect(list.scrollTop).toBe(300);
});

/** The call entry `id` by `agent` to `name`, as `status` says, of `kind`. */
function callEntry(
  id: number,
  name: string,
  status: ToolCall["status"] = "running",
  fields: Partial<Entry> = {},
  kind: ToolCall["kind"] = "tool",
): Entry {
  const call: ToolCall = {
    callId: `k${id}`,
    name,
    summary: name,
    args: { file_path: `${id}.py` },
    status,
    output: "",
    kind,
  };
  return entry(id, "tool", "", {
    agent: "agent-3",
    speaker: "agent-3",
    action: "inspect",
    call,
    ...fields,
  });
}

test("a call finishing draws again only its own line, not the messages nor its group's others", () => {
  const message = entry(1, "assistant", "one", { agent: "agent-3", speaker: "agent-3" });
  const read = callEntry(2, "Read", "passed");
  const browsing = { ...NO_BROWSING, collapses: new Map([[2, "expanded" as const]]) };
  const view = render(
    <Conversation
      name="today"
      entries={[message, read, callEntry(3, "Bash")]}
      browsing={browsing}
    />,
  );
  vi.mocked(Markdown).mockClear();
  vi.mocked(readCallResult).mockClear();

  view.rerender(
    <Conversation
      name="today"
      entries={[message, read, callEntry(3, "Bash", "passed")]}
      browsing={browsing}
    />,
  );

  expect(markdownRendered()).toEqual([]);
  expect(vi.mocked(readCallResult).mock.calls.map(([call]) => call.name)).toEqual(["Bash"]);
  expect(screen.getAllByRole("option").map((line) => line.textContent)).toEqual([
    "Read 2.py 0 lines",
    'Bash {"file_path": "3.py"} ',
  ]);
});

test("a click on a group's head goes to its listener with the group's id", () => {
  const toggled: number[] = [];
  render(
    <Conversation
      name="today"
      entries={[callEntry(4, "Read"), callEntry(5, "Read")]}
      onToggleGroup={(id) => toggled.push(id)}
    />,
  );

  fireEvent.click(screen.getByRole("button", { name: "2 tool calls Read ×2" }));

  expect(toggled).toEqual([4]);
});

test("a group left collapsed shows no lines, and the call marked in an expanded one is selected", () => {
  const entries = [callEntry(4, "Read", "passed"), callEntry(5, "Grep", "passed")];
  const collapsed = { ...marking(5), collapses: new Map([[4, "collapsed" as const]]) };
  const view = render(<Conversation name="today" entries={entries} browsing={collapsed} />);
  expect(screen.queryAllByRole("option")).toEqual([]);

  const expanded = { ...marking(5), collapses: new Map([[4, "expanded" as const]]) };
  view.rerender(<Conversation name="today" entries={entries} browsing={expanded} />);

  expect(screen.getAllByRole("option").map((line) => line.getAttribute("aria-selected"))).toEqual([
    "false",
    "true",
  ]);
});

test("the planner's request to orbit names the planner, as its heading does", () => {
  const request = callEntry(4, "get_task", "no_result", { agent: "a-1", speaker: null }, "request");
  const browsing = { ...NO_BROWSING, collapses: new Map([[4, "expanded" as const]]) };

  render(<Conversation name="today" entries={[request]} browsing={browsing} />);

  expect(screen.getByRole("option").textContent).toBe("Planner asked orbit get_task no reply");
});

test("a collapsed group still shows its waiting request under its box, not counted in its head", () => {
  const entries = [
    ...[4, 5, 6, 7, 8].map((id) => callEntry(id, "Read", "passed")),
    callEntry(9, "complete_task", "running", {}, "request"),
  ];
  const browsing = { ...NO_BROWSING, collapses: new Map([[4, "collapsed" as const]]) };

  const { container } = render(<Conversation name="today" entries={entries} browsing={browsing} />);

  expect(screen.getByRole("button", { name: "5 tool calls Read ×5" })).not.toBeNull();
  const [request] = screen.getAllByRole("option");
  expect(request?.textContent).toBe("agent-3 asked orbit complete_task waiting…");
  expect(request?.closest(".tools")).toBeNull();
  expect(container.querySelector(".tools + .requests")).not.toBeNull();
});

test("a run of requests alone draws no box of calls", () => {
  const request = callEntry(4, "get_task", "running", {}, "request");

  const { container } = render(<Conversation name="today" entries={[request]} />);

  expect(container.querySelector(".tools")).toBeNull();
  expect(screen.getByRole("listbox", { name: "Requests to orbit" })).not.toBeNull();
});
