import type { EventEnvelope, History, HistoryPage, Snapshot } from "../protocol";

const LOADING_EARLIER = "Loading earlier messages…";

export const LOAD_EARLIER_LABEL = "Load earlier messages";

const TRIMMED_EARLIER = "Older events were removed (session_log_mb)";

function wordNoEarlier(role: string): string {
  return `No earlier ${role} messages`;
}

const PAGE_LIMIT = 200;

export type Paging =
  | { readonly kind: "none" }
  | { readonly kind: "trimmed" }
  | { readonly kind: "more"; readonly session: string; readonly oldest: number }
  | { readonly kind: "loading"; readonly session: string; readonly oldest: number }
  | {
      readonly kind: "refused";
      readonly session: string;
      readonly oldest: number;
      readonly why: string;
    };

export const NO_PAGING: Paging = { kind: "none" };

const TRIMMED_PAGING: Paging = { kind: "trimmed" };

function pagingFrom(session: string, envelopes: readonly EventEnvelope[]): Paging {
  const oldest = envelopes[0]?.seq;
  return oldest === undefined ? NO_PAGING : { kind: "more", session, oldest };
}

export function readPaging(snapshot: Snapshot): Paging {
  return pagingFrom(snapshot.session.id, snapshot.transcript ?? []);
}

/** A page still loading is then ignored when it comes, as it would leave a gap; a refusal stays. */
export function reopenPaging(
  paging: Paging,
  session: string | null,
  oldest: number | null,
): Paging {
  if (oldest === null || session === null) {
    return paging;
  }
  return paging.kind === "refused" ? { ...paging, oldest } : { kind: "more", session, oldest };
}

/** Only ever moves where `paging` asks from back, so a page received never moves it forward. */
export function rebasePaging(paging: Paging, oldest: number | null): Paging {
  const askable = paging.kind === "more" || paging.kind === "refused";
  return askable && oldest !== null && oldest < paging.oldest ? { ...paging, oldest } : paging;
}

/** Whether the button loading earlier messages is ready or waits for a page; `null` at the start. */
export type Earlier = "ready" | "loading" | null;

const EARLIER: Readonly<Record<Paging["kind"], Earlier>> = {
  none: null,
  trimmed: null,
  more: "ready",
  loading: "loading",
  refused: "ready",
};

export function findEarlier(paging: Paging): Earlier {
  return EARLIER[paging.kind];
}

export type AskedBy = "key" | "scroll";

export function requestEarlier(paging: Paging, by: AskedBy, role: string | null): History | null {
  const askable = paging.kind === "more" || (paging.kind === "refused" && by === "key");
  if (!askable) {
    return null;
  }
  const asked: History = {
    type: "history",
    session: paging.session,
    before_seq: paging.oldest,
    limit: PAGE_LIMIT,
  };
  return role === null ? asked : { ...asked, role };
}

export function askEarlier(paging: Paging): Paging {
  if (paging.kind !== "more" && paging.kind !== "refused") {
    return paging;
  }
  return { kind: "loading", session: paging.session, oldest: paging.oldest };
}

export function refusePaging(paging: Paging, why: string): Paging {
  return paging.kind === "loading" ? { ...paging, kind: "refused", why } : paging;
}

export function losePaging(paging: Paging): Paging {
  return paging.kind === "loading" ? { ...paging, kind: "more" } : paging;
}

/** `null` when `page` isn't the one `paging` waits for. */
export function receivePage(paging: Paging, page: HistoryPage): Paging | null {
  if (paging.kind !== "loading" || page.session !== paging.session) {
    return null;
  }
  if (page.more) {
    return pagingFrom(paging.session, page.events);
  }
  return page.trimmed ? TRIMMED_PAGING : NO_PAGING;
}

export function pagingNote(paging: Paging, role: string | null = null): string | null {
  switch (paging.kind) {
    case "none":
      return role === null ? null : wordNoEarlier(role);
    case "loading":
      return LOADING_EARLIER;
    case "refused":
      return paging.why;
    case "trimmed":
      return TRIMMED_EARLIER;
    default:
      return null;
  }
}
