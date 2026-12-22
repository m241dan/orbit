/**
 * Paging back through the session viewed, a page above the conversation at a time, as
 * `orbit_tui.view.history` does.
 */

import type { EventEnvelope, History, HistoryPage, Snapshot } from "../protocol";

/** Shown at the top of the conversation while a page of earlier events loads. */
export const LOADING_EARLIER = "Loading earlier messages…";

/** Shown at the top of the conversation once paging reaches events trimmed from the log. */
export const TRIMMED_EARLIER = "Older events were removed (session_log_mb)";

/** Shown at the top of a conversational role's tab once its paging finds no earlier events. */
export function wordNoEarlier(role: string): string {
  return `No earlier ${role} messages`;
}

/** How many earlier events a page asks for. */
export const PAGE_LIMIT = 200;

/**
 * How far back the conversation shows its session: nothing earlier to ask for, nothing earlier
 * kept, the log having trimmed it, or the events before the one `oldest`, by its seq, of the
 * session `session`, which may be asked for, are `loading`, or were refused as `why` says, and
 * may be asked for again.
 */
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

/** Nothing earlier to ask for. */
export const NO_PAGING: Paging = { kind: "none" };

/** Nothing earlier to ask for, earlier events having been trimmed from the log. */
const TRIMMED_PAGING: Paging = { kind: "trimmed" };

/** How far back `envelopes`, the oldest of the session `session`, go: earlier ones may remain. */
function pagingFrom(session: string, envelopes: readonly EventEnvelope[]): Paging {
  const oldest = envelopes[0]?.seq;
  return oldest === undefined ? NO_PAGING : { kind: "more", session, oldest };
}

/** How far back `snapshot`'s transcript goes; with any, earlier events may remain. */
export function readPaging(snapshot: Snapshot): Paging {
  return pagingFrom(snapshot.session.id, snapshot.transcript ?? []);
}

/**
 * `paging` once the conversation drops its oldest entries, the oldest event it still shows of the
 * session `session` being the one `oldest`, by its seq: the events before it may be asked for
 * again, the page loading then ignored when it comes, since it would leave a gap, and a refusal
 * kept, asking from there; as it is when no event added what it still shows, `null`, or it views
 * no session.
 */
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

/**
 * `paging` asking for the events before the one `oldest`, by its seq, where it may ask for them
 * and `oldest` is earlier than the one it asks from; as it is otherwise, so a page received never
 * moves where it asks from forward again.
 */
export function rebasePaging(paging: Paging, oldest: number | null): Paging {
  const askable = paging.kind === "more" || paging.kind === "refused";
  return askable && oldest !== null && oldest < paging.oldest ? { ...paging, oldest } : paging;
}

/**
 * How the user asks for earlier events: with `k` on the first entry, which asks again after a
 * refusal, or by scrolling to the top with the mouse, which asks once per page.
 */
export type AskedBy = "key" | "scroll";

/**
 * The `History` asking for the page before the oldest event shown in `paging`, as the user asks
 * `by`, of the conversational role `role`'s events alone when given; none while one loads, when
 * no earlier events remain, or by scrolling after a refusal.
 */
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

/** `paging` once its earlier page is asked for: loading, if it could be asked for. */
export function askEarlier(paging: Paging): Paging {
  if (paging.kind !== "more" && paging.kind !== "refused") {
    return paging;
  }
  return { kind: "loading", session: paging.session, oldest: paging.oldest };
}

/** `paging` once the page it loads is refused as `why` says, so it can be asked for again. */
export function refusePaging(paging: Paging, why: string): Paging {
  return paging.kind === "loading" ? { ...paging, kind: "refused", why } : paging;
}

/** `paging` once the page it loads can't come, its request lost with the link: askable again. */
export function losePaging(paging: Paging): Paging {
  return paging.kind === "loading" ? { ...paging, kind: "more" } : paging;
}

/**
 * How far back the conversation goes once `page` is shown above it; `null` when `page` isn't
 * one `paging` waits for. An empty page ends the paging, as it moves nothing back, and the last
 * page says whether earlier events were trimmed.
 */
export function receivePage(paging: Paging, page: HistoryPage): Paging | null {
  if (paging.kind !== "loading" || page.session !== paging.session) {
    return null;
  }
  if (page.more) {
    return pagingFrom(paging.session, page.events);
  }
  return page.trimmed ? TRIMMED_PAGING : NO_PAGING;
}

/**
 * What shows at the top of a tab in `paging`: that a page loads, why it was refused, that earlier
 * events were trimmed from the log, or, for the tab of the conversational role `role`, once its
 * paging ends, that it has no earlier messages.
 */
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
