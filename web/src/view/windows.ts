/** Which window `h`/`j`/`k`/`l` reach from each window, as `orbit.tui.view.windows` says. */

/** A window the user can select, whose keys then work. */
export type WindowName = "conversation" | "detail" | "prompt" | SidebarWindow;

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
 * the sidebar on their right.
 */
const NEIGHBORS: Readonly<Record<WindowName, Moves>> = {
  conversation: { j: "prompt", l: "tasks" },
  detail: { k: "conversation", j: "prompt", l: "tasks" },
  prompt: { k: "conversation", l: "steps" },
  tasks: { h: "conversation", j: "steps" },
  steps: { h: "prompt", k: "tasks", j: "agents" },
  agents: { h: "prompt", k: "steps" },
};

/** The conversation's moves that differ while its detail pane is open. */
const OPEN_DETAIL_NEIGHBORS: Moves = { j: "detail" };

/**
 * The windows in the sidebar, which `h`/`j`/`k`/`l` skip while `ctrl+b` hides it, or the detail
 * pane's inspector covers it.
 */
const SIDEBAR_WINDOWS: readonly WindowName[] = ["tasks", "steps", "agents"];

/** Whether `window` is in the sidebar, which `ctrl+b` hides. */
export function isSidebarWindow(window: WindowName): window is SidebarWindow {
  return SIDEBAR_WINDOWS.includes(window);
}

/**
 * The windows `h`/`j`/`k`/`l` reach from `selected`, given whether the detail pane is open and
 * whether the `sidebar` shows: the sidebar's windows skipped while it's hidden or the pane is open,
 * since the pane's inspector covers it.
 */
export function neighbors(selected: WindowName, detailOpen: boolean, sidebar: Sidebar): Moves {
  const base = NEIGHBORS[selected];
  const moves =
    selected === "conversation" && detailOpen ? { ...base, ...OPEN_DETAIL_NEIGHBORS } : base;
  if (sidebar === "shown" && !detailOpen) {
    return moves;
  }
  return Object.fromEntries(Object.entries(moves).filter(([, window]) => !isSidebarWindow(window)));
}
