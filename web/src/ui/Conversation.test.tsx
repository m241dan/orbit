/** The conversation window: its title, and its entries as each kind draws them. */

import { fireEvent, render, screen, within } from "@testing-library/react";
import type { Entry } from "../state/conversation";
import { type Browsing, NO_BROWSING } from "../view/browsing";
import type { EntryKind } from "../view/transcript";
import type { Working } from "../view/working";
import { Conversation } from "./Conversation";
import { Markdown } from "./Markdown";

// Markdown as it is, wrapped in a spy so tests can count which texts each render parsed.
vi.mock("./Markdown", async (importActual) => {
  const actual = await importActual<typeof import("./Markdown")>();
  return { Markdown: vi.fn(actual.Markdown) };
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
    agent: null,
    turn: null,
    speaker: null,
    spinner: null,
    action: "toggle",
    call: null,
    tab: null,
    ...fields,
  };
}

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
  expect(items()[0]?.textContent).toBe("Look: x and ");
});

test("an empty message and malformed markdown render without error", () => {
  shown(entry(1, "assistant", ""), entry(2, "assistant", "**open [link( ```"));

  expect(items()).toHaveLength(2);
  expect(items()[1]?.textContent).toContain("**open [link(");
});

test("the user's prompt starts with its marker, as markdown", () => {
  shown(entry(1, "prompt", "Do **this**"));

  const prompt = items()[0];
  expect(prompt?.className).toContain("entry-prompt");
  expect(prompt?.textContent).toBe("❯Do this");
  expect(prompt?.querySelector("strong")?.textContent).toBe("this");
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
  expect(collapsed.textContent).toBe("▸ line 1 (+15 lines)");
  expect(screen.queryByText(/line 16/)).toBeNull();

  fireEvent.click(collapsed);

  expect(onToggle).toHaveBeenCalledWith(1);
  expect(onMark).toHaveBeenCalledWith(1);
});

test("a long prompt expanded shows every line behind its marker", () => {
  const text = Array.from({ length: 16 }, (_, index) => `line ${index + 1}`).join("\n");
  const browsing = { ...NO_BROWSING, collapses: new Map([[1, "expanded" as const]]) };

  render(<Conversation name="today" entries={[entry(1, "prompt", text)]} browsing={browsing} />);

  expect(screen.getByRole("button", { expanded: true }).textContent).toBe("▾");
  expect(screen.getByText(/line 16/)).toBeTruthy();
});

test("a prompt of 15 lines starts expanded", () => {
  const text = Array.from({ length: 15 }, (_, index) => `line ${index + 1}`).join("\n");
  shown(entry(1, "prompt", text));

  expect(screen.getByRole("button", { expanded: true }).textContent).toBe("▾");
  expect(screen.getByText(/line 15/)).toBeTruthy();
});

test("an agent's messages are headed by its label only when the speaker changes", () => {
  shown(
    entry(1, "assistant", "one", { agent: "agent-3", speaker: "agent-3" }),
    entry(2, "assistant", "two", { agent: "agent-3", speaker: "agent-3" }),
    entry(3, "assistant", "three", { agent: "agent-4", speaker: "agent-4" }),
    entry(4, "assistant", "plan", { agent: "planner" }),
  );

  const labels = items().map((item) => item.querySelector(".speaker")?.textContent ?? null);
  expect(labels).toEqual(["agent-3", null, "agent-4", null]);
});

test("speakers are headed by who spoke before them within the tab shown", () => {
  const entries = [
    entry(1, "assistant", "a", { agent: "agent-1", speaker: "agent-1", tab: "coder" }),
    entry(2, "assistant", "b", { agent: "agent-2", speaker: "agent-2", tab: "checker" }),
    entry(3, "assistant", "c", { agent: "agent-1", speaker: "agent-1", tab: "coder" }),
  ];
  const tabs = [
    { key: null, name: "All", label: "All", lane: null },
    { key: "coder", name: "coder", label: "coder", lane: null },
  ];
  const view = render(<Conversation name="today" entries={entries} tabs={tabs} />);
  const labels = () => items().map((item) => item.querySelector(".speaker")?.textContent ?? null);
  expect(labels()).toEqual(["agent-1", "agent-2", "agent-1"]);

  view.rerender(<Conversation name="today" entries={entries} tabs={tabs} active="coder" />);

  expect(labels()).toEqual(["agent-1", null]);
});

test("a thinking message is dim, and entries are styled by their kinds", () => {
  shown(
    entry(1, "assistant", "hmm", { turn: "t1" }),
    entry(2, "error", "Boom"),
    entry(3, "user", "Task 3: Add login"),
    entry(4, "rule", "done"),
  );

  expect(items().map((item) => item.className)).toEqual([
    "entry entry-assistant thinking",
    "entry entry-error",
    "entry entry-user",
    "entry entry-rule",
  ]);
  expect(document.querySelector(".entry-error .plain")?.textContent).toBe("Boom");
  expect(document.querySelector(".entry-rule .rule")?.textContent).toBe("done");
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

const running: Working = [{ agent: null, since: 0, calls: [] }];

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
  expect(items().map((item) => item.className)).toEqual([
    "entry entry-assistant",
    "entry entry-assistant",
  ]);
});

test("a tab clicked with nothing listening changes nothing", () => {
  const tabs = [{ key: null, name: "All", label: "All", lane: null }];
  render(<Conversation name="today" entries={[]} tabs={tabs} />);

  fireEvent.click(screen.getByRole("tab", { name: "All" }));

  expect(screen.getByRole("tab", { selected: true }).textContent).toBe("All");
});

/** Browsing that marks the entry `id` of All, active. */
function marking(id: number): Browsing {
  return { ...NO_BROWSING, focus: "active", marks: new Map([[null, id]]) };
}

test("the marked entry carries the marker in its gutter, and no other does", () => {
  render(
    <Conversation
      name="today"
      entries={[entry(1, "assistant", "one"), entry(2, "assistant", "two")]}
      browsing={marking(2)}
    />,
  );

  const [first, second] = items() as [HTMLElement, HTMLElement];
  expect(first.querySelector(".gutter")).toBeNull();
  expect(first.getAttribute("aria-current")).toBeNull();
  expect(second.querySelector(".gutter")?.textContent).toBe("▌");
  expect(second.getAttribute("aria-current")).toBe("true");
  expect(second.className).toContain("marked");
});

test("an entry of several lines collapses to its first line and a count, and a one-line entry has no marker", () => {
  const long = entry(1, "error", "first\ntwo\nthree\nfour\nfive");
  const short = entry(2, "error", "alone");
  const view = render(<Conversation name="today" entries={[long, short]} />);
  expect(within(items()[0] as HTMLElement).getByRole("button").textContent).toBe("▾");
  expect(within(items()[1] as HTMLElement).queryByRole("button")).toBeNull();

  const browsing = { ...NO_BROWSING, collapses: new Map([[1, "collapsed" as const]]) };
  view.rerender(<Conversation name="today" entries={[long, short]} browsing={browsing} />);

  expect(items()[0]?.textContent).toBe("▸ first (+4 lines)");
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
  const tabs = [
    { key: null, name: "All", label: "All", lane: null },
    { key: "coder", name: "coder", label: "coder", lane: null },
  ];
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

test("a mark held while the detail pane covers the timeline is scrolled to afresh once it shows again", () => {
  const entries = [entry(1, "assistant", "one"), entry(2, "assistant", "two")];
  const view = render(<Conversation name="today" entries={entries} browsing={marking(2)} />);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  placed(items()[1] as HTMLElement, 950, 50);
  view.rerender(
    <Conversation name="today" entries={entries} browsing={marking(2)} timeline="covered" />,
  );
  list.scrollTop = 0;

  view.rerender(
    <Conversation name="today" entries={entries} browsing={marking(2)} timeline="shown" />,
  );

  expect(list.scrollTop).toBe(900);
});

test("output added while the detail pane covers the timeline is followed once it shows again", () => {
  const first = entry(1, "assistant", "one");
  const view = shown(first);
  const list = screen.getByRole("list");
  sized(list, 100, 1000);
  view.rerender(<Conversation name="today" entries={[first]} />);
  expect(list.scrollTop).toBe(1000);
  const entries = [first, entry(2, "assistant", "two")];

  sized(list, 100, 1200);
  view.rerender(<Conversation name="today" entries={entries} timeline="covered" />);
  expect(list.scrollTop).toBe(1000);

  view.rerender(<Conversation name="today" entries={entries} timeline="shown" />);
  expect(list.scrollTop).toBe(list.scrollHeight);
});

test("the working row hides while the detail pane covers the timeline and shows along with it", () => {
  const entries = [entry(1, "assistant", "one")];
  const view = render(
    <Conversation name="today" entries={entries} working={running} timeline="covered" />,
  );
  expect(screen.queryByRole("list", { name: "Working" })).toBeNull();

  view.rerender(<Conversation name="today" entries={entries} working={running} timeline="shown" />);

  expect(screen.getByRole("list", { name: "Working" })).toBeTruthy();
});
