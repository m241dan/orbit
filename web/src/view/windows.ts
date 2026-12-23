export type WindowName = "conversation" | "detail" | "prompt" | "flow" | SidebarWindow;

export type CentreView = "conversation" | "flow";

export type SidebarWindow = "tasks" | "steps" | "agents";

export type Direction = "h" | "j" | "k" | "l";

export type Sidebar = "shown" | "hidden";

type Moves = Readonly<Partial<Record<Direction, WindowName>>>;

const NEIGHBORS: Readonly<Record<WindowName, Moves>> = {
  conversation: { j: "prompt", l: "tasks" },
  flow: { l: "tasks" },
  detail: { k: "conversation", j: "prompt", l: "tasks" },
  prompt: { k: "conversation", l: "steps" },
  tasks: { h: "conversation", j: "steps" },
  steps: { h: "prompt", k: "tasks", j: "agents" },
  agents: { h: "prompt", k: "steps" },
};

const FLOW_PLACES: ReadonlySet<WindowName> = new Set(["conversation", "detail", "prompt"]);

const OPEN_DETAIL_NEIGHBORS: Moves = { j: "detail" };

const SIDEBAR_WINDOWS: readonly SidebarWindow[] = ["tasks", "steps", "agents"];

export function isSidebarWindow(window: WindowName): window is SidebarWindow {
  return (SIDEBAR_WINDOWS as readonly WindowName[]).includes(window);
}

const STAND_INS: Readonly<Record<SidebarWindow, WindowName>> = {
  tasks: "steps",
  steps: "agents",
  agents: "prompt",
};

/** The sidebar's windows are skipped while the detail pane is open, as its inspector covers it. */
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

function placeFlow(moves: Moves): Moves {
  return Object.fromEntries(
    Object.entries(moves).map(([key, window]) => [key, FLOW_PLACES.has(window) ? "flow" : window]),
  );
}

function skipHidden(moves: Moves, selected: WindowName, shown: readonly SidebarWindow[]): Moves {
  return Object.fromEntries(
    Object.entries(moves).flatMap(([key, window]) => {
      const reached = findShownWindow(window, shown);
      return reached === selected ? [] : [[key, reached]];
    }),
  );
}

function findShownWindow(window: WindowName, shown: readonly SidebarWindow[]): WindowName {
  return isSidebarWindow(window) && !shown.includes(window)
    ? findShownWindow(STAND_INS[window], shown)
    : window;
}
