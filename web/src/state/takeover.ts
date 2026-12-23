export type Takeover = "settled" | "asking" | "answered";

export const NO_TAKEOVER: Takeover = "settled";

export function followOffer(offered: boolean): Takeover {
  return offered ? "asking" : NO_TAKEOVER;
}

export function answerTakeover(takeover: Takeover): Takeover {
  return takeover === "asking" ? "answered" : takeover;
}

export function refuseTakeover(takeover: Takeover): Takeover {
  return takeover === "answered" ? "asking" : takeover;
}
