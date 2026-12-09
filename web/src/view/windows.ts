/** Which window `h`/`j`/`k`/`l` reach from each window, as `orbit.tui.view.windows` says. */

/** A window the user can select, whose keys then work. */
export type WindowName = "conversation" | "detail" | "prompt" | "flow" | SidebarWindow;

/** What the centre shows: the conversation, or the Flow view in its place. */
export type CentreView = "conversation" | "flow";

/** A window in the sidebar, which `ctrl+b` hides. */
export type SidebarWindow = "tasks" | "steps" | "agents";

/** A key that moves between windows. */
export type Direction = "h" | "j" | "k" | "l";

/** Whether the sidebar shows, or `ctrl+b` hid it. */
export type Sidebar = "shown" | "hidden";

type Moves = Readonly<Partial<Record<Direction, WindowName>>>;

/**
 * The window reached from each window by `h`/`j`/`k`/`l`; missing means an edge. The
 * conversation over the prompt, with its detail pane, while it's open, between them, though it
 * shows in the right panel, and the task list over the verification steps over the agents pane in
 * the sidebar on their right. The Flow view, in the conversation's place, has only the sidebar
 * beside it.
 */
const NEIGHBORS: Readonly<Record<WindowName, Moves>> = {
  conversation: { j: "prompt", l: "tasks" },
  flow: { l: "tasks" },
  detail: { k: "conversation", j: "prompt", l: "tasks" },
  prompt: { k: "conversation", l: "steps" },
  tasks: { h: "conversation", j: "steps" },
  steps: { h: "prompt", k: "tasks", j: "agents" },
  agents: { h: "prompt", k: "steps" },
};

/** The windows the Flow view stands in for, while it shows in the conversation's place. */
const FLOW_PLACES: ReadonlySet<WindowName> = new Set(["conversation", "detail", "prompt"]);

/** The conversation's moves that differ while its detail pane is open. */
const OPEN_DETAIL_NEIGHBORS: Moves = { j: "detail" };

/**
 * The windows in the sidebar, which `h`/`j`/`k`/`l` skip while `ctrl+b` hides it, or the detail
 * pane's inspector covers it.
 */
const SIDEBAR_WINDOWS: readonly SidebarWindow[] = ["tasks", "steps", "agents"];

/** Whether `window` is in the sidebar, which `ctrl+b` hides. */
export function isSidebarWindow(window: WindowName): window is SidebarWindow {
  return (SIDEBAR_WINDOWS as readonly WindowName[]).includes(window);
}

/**
 * The window standing in for each of the sidebar's windows a tab doesn't show, as a move to it
 * goes on past it: the next one down the sidebar, and the prompt after the last.
 */
const STAND_INS: Readonly<Record<SidebarWindow, WindowName>> = {
  tasks: "steps",
  steps: "agents",
  agents: "prompt",
};

/**
 * The windows `h`/`j`/`k`/`l` reach from `selected`, given whether the detail pane is open,
 * whether the `sidebar` shows, and the sidebar's windows the tab `shown` shows: the sidebar's
 * windows skipped while it's hidden or the pane is open, since the pane's inspector covers it;
 * else a move to a window the tab doesn't show going on to the one standing in for it, and
 * nowhere if that's `selected`. While the `centre` shows Flow, a move to the conversation, its
 * detail pane or the prompt reaches Flow, in their place.
 */
export function neighbors(
  selected: WindowName,
  detailOpen: boolean,
  sidebar: Sidebar,
  shown: readonly SidebarWindow[] = SIDEBAR_WINDOWS,
  centre: CentreView = "conversation",
): Moves {
  const base = NEIGHBORS[selected];
  const moves =
    selected === "conversation" && detailOpen ? { ...base, ...OPEN_DETAIL_NEIGHBORS } : base;
  const reached =
    sidebar === "shown" && !detailOpen
      ? skipHidden(moves, selected, shown)
      : Object.fromEntries(Object.entries(moves).filter(([, window]) => !isSidebarWindow(window)));
  return centre === "flow" ? placeFlow(reached) : reached;
}

/**
 * `moves`, each to a window the Flow view stands in for reaching Flow instead; none starts from
 * Flow, whose only move is to the sidebar.
 */
function placeFlow(moves: Moves): Moves {
  return Object.fromEntries(
    Object.entries(moves).map(([key, window]) => [key, FLOW_PLACES.has(window) ? "flow" : window]),
  );
}

/** `moves` from `selected`, each to a window the tab doesn't show going on past it. */
function skipHidden(moves: Moves, selected: WindowName, shown: readonly SidebarWindow[]): Moves {
  return Object.fromEntries(
    Object.entries(moves).flatMap(([key, window]) => {
      const reached = findShownWindow(window, shown);
      return reached === selected ? [] : [[key, reached]];
    }),
  );
}

/** `window`, if it's shown or outside the sidebar, else the shown window standing in for it. */
function findShownWindow(window: WindowName, shown: readonly SidebarWindow[]): WindowName {
  return isSidebarWindow(window) && !shown.includes(window)
    ? findShownWindow(STAND_INS[window], shown)
    : window;
}
