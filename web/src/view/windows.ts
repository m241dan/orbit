/** Which window `h`/`j`/`k`/`l` reach from each window, as `orbit.tui.view.windows` says. */

/** A window the user can select, whose keys then work. */
export type WindowName = "conversation" | "detail" | "prompt";

/** A key that moves between windows. */
export type Direction = "h" | "j" | "k" | "l";

type Moves = Readonly<Partial<Record<Direction, WindowName>>>;

/**
 * The window reached from each window by `h`/`j`/`k`/`l`; missing means an edge. The
 * conversation over the prompt, with its detail pane, while it's open, between them; the
 * sidebar's windows join as they come.
 */
const NEIGHBORS: Readonly<Record<WindowName, Moves>> = {
  conversation: { j: "prompt" },
  detail: { k: "conversation", j: "prompt" },
  prompt: { k: "conversation" },
};

/** The conversation's moves that differ while its detail pane is open. */
const OPEN_DETAIL_NEIGHBORS: Moves = { j: "detail" };

/** The windows `h`/`j`/`k`/`l` reach from `selected`, given whether the detail pane is open. */
export function neighbors(selected: WindowName, detailOpen: boolean): Moves {
  const moves = NEIGHBORS[selected];
  return selected === "conversation" && detailOpen ? { ...moves, ...OPEN_DETAIL_NEIGHBORS } : moves;
}
