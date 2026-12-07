/** Which window `h`/`j`/`k`/`l` reach from each window, as `orbit.tui.view.windows` says. */

/** A window the user can select, whose keys then work. */
export type WindowName = "conversation" | "detail" | "prompt" | SidebarWindow;

/** A window in the sidebar, which `ctrl+b` hides. */
export type SidebarWindow = "tasks" | "agents";

/** A key that moves between windows. */
export type Direction = "h" | "j" | "k" | "l";

/** Whether the sidebar shows, or `ctrl+b` hid it. */
export type Sidebar = "shown" | "hidden";

type Moves = Readonly<Partial<Record<Direction, WindowName>>>;

/**
 * The window reached from each window by `h`/`j`/`k`/`l`; missing means an edge. The
 * conversation over the prompt, with its detail pane, while it's open, between them, and the
 * task list over the agents pane in the sidebar on their right; the verification steps, which the
 * TUI puts between those two, join when they come.
 */
const NEIGHBORS: Readonly<Record<WindowName, Moves>> = {
  conversation: { j: "prompt", l: "tasks" },
  detail: { k: "conversation", j: "prompt", l: "tasks" },
  prompt: { k: "conversation" },
  tasks: { h: "conversation", j: "agents" },
  agents: { h: "prompt", k: "tasks" },
};

/** The conversation's moves that differ while its detail pane is open. */
const OPEN_DETAIL_NEIGHBORS: Moves = { j: "detail" };

/** The windows in the sidebar, which `h`/`j`/`k`/`l` skip while `ctrl+b` hides it. */
const SIDEBAR_WINDOWS: readonly WindowName[] = ["tasks", "agents"];

/** Whether `window` is in the sidebar, which `ctrl+b` hides. */
export function isSidebarWindow(window: WindowName): window is SidebarWindow {
  return SIDEBAR_WINDOWS.includes(window);
}

/**
 * The windows `h`/`j`/`k`/`l` reach from `selected`, given whether the detail pane is open and
 * whether the `sidebar` shows.
 */
export function neighbors(selected: WindowName, detailOpen: boolean, sidebar: Sidebar): Moves {
  const base = NEIGHBORS[selected];
  const moves =
    selected === "conversation" && detailOpen ? { ...base, ...OPEN_DETAIL_NEIGHBORS } : base;
  if (sidebar === "shown") {
    return moves;
  }
  return Object.fromEntries(Object.entries(moves).filter(([, window]) => !isSidebarWindow(window)));
}
