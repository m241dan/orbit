/**
 * The offer of a freed repository, as `orbit.tui.view.takeover.TakeoverOffer` follows it: asked
 * about while it's open, one modal at a time, and asked again if an answer is refused while it's
 * still open.
 */

/**
 * Where the offer of the repository stands: `settled`, none open; `asking`, open and its modal
 * showing; `answered`, open with the user's answer sent and its outcome awaited.
 */
export type Takeover = "settled" | "asking" | "answered";

/** No offer open, as the app opens. */
export const NO_TAKEOVER: Takeover = "settled";

/** The offer once a `Snapshot` says whether the repository is `offered`: asking if it is. */
export function followOffer(offered: boolean): Takeover {
  return offered ? "asking" : NO_TAKEOVER;
}

/** `takeover` once the user answers its modal: awaiting the answer's outcome. */
export function answerTakeover(takeover: Takeover): Takeover {
  return takeover === "asking" ? "answered" : takeover;
}

/** `takeover` once the answer sent is refused: asking again while the offer is still open. */
export function refuseTakeover(takeover: Takeover): Takeover {
  return takeover === "answered" ? "asking" : takeover;
}
