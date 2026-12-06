/** Paging back through the session viewed: asking for earlier pages, and what each answer makes. */

import type { HistoryPage, Snapshot } from "../protocol";
import {
  earlierRequest,
  LOADING_EARLIER,
  NO_PAGING,
  type Paging,
  pageArrived,
  pagingAsked,
  pagingNote,
  pagingOf,
  pagingRefused,
  TRIMMED_EARLIER,
} from "./history";

/** A Snapshot of s1 whose transcript's events have the seqs `seqs`. */
function snapshot(...seqs: number[]): Snapshot {
  const transcript = seqs.map((seq) => ({
    seq,
    session: "s1",
    payload: { type: "notice" as const, text: "hi" },
  }));
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    model_choices: [],
    review: null,
    settings: {},
    steps: [],
    tasks: [],
    transcript,
  } as unknown as Snapshot;
}

/**
 * The page of `session` whose events have the seqs `seqs`, with `more` before them, saying
 * whether earlier events were `trimmed`.
 */
function page(more: boolean, seqs: number[], session = "s1", trimmed = false): HistoryPage {
  const events = seqs.map((seq) => ({ seq, session, payload: { type: "notice", text: "hi" } }));
  return { type: "history_page", session, more, trimmed, events } as HistoryPage;
}

const more: Paging = { kind: "more", session: "s1", oldest: 7 };

/** Paging once the last page, saying earlier events were trimmed, has come. */
const trimmed = pageArrived(pagingAsked(more), page(false, [3], "s1", true)) as Paging;

test("a snapshot's transcript pages back from its oldest event, and an empty one doesn't", () => {
  expect(pagingOf(snapshot(7, 8))).toEqual(more);
  expect(pagingOf(snapshot())).toEqual(NO_PAGING);
});

test("the request asks for 200 events before the oldest shown", () => {
  expect(earlierRequest(more, "key")).toEqual({
    type: "history",
    session: "s1",
    before_seq: 7,
    limit: 200,
  });
});

test("nothing is asked while a page loads or none remain", () => {
  expect(earlierRequest(pagingAsked(more), "key")).toBeNull();
  expect(earlierRequest(NO_PAGING, "key")).toBeNull();
});

test("after a refusal the key asks again, but scrolling doesn't", () => {
  const refused = pagingRefused(pagingAsked(more), "locked");

  expect(earlierRequest(refused, "key")?.before_seq).toBe(7);
  expect(earlierRequest(refused, "scroll")).toBeNull();
  expect(pagingAsked(refused).kind).toBe("loading");
});

test("asking with nothing to ask for, or a refusal of nothing loading, changes nothing", () => {
  expect(pagingAsked(NO_PAGING)).toBe(NO_PAGING);
  expect(pagingRefused(more, "locked")).toBe(more);
});

test("a page pages back from its oldest event while more remain", () => {
  expect(pageArrived(pagingAsked(more), page(true, [3, 5]))).toEqual({ ...more, oldest: 3 });
});

test("a page with no more, or with no events, ends the paging", () => {
  expect(pageArrived(pagingAsked(more), page(false, [3]))).toEqual(NO_PAGING);
  expect(pageArrived(pagingAsked(more), page(true, []))).toEqual(NO_PAGING);
});

test("a page not waited for, or of another session, is no answer", () => {
  expect(pageArrived(more, page(true, [3]))).toBeNull();
  expect(pageArrived(pagingAsked(more), page(true, [3], "s2"))).toBeNull();
});

test("the note says a page loads, or why it was refused, and nothing otherwise", () => {
  expect(pagingNote(pagingAsked(more))).toBe(LOADING_EARLIER);
  expect(pagingNote(pagingRefused(pagingAsked(more), "locked"))).toBe("locked");
  expect(pagingNote(more)).toBeNull();
});

test("a last page saying earlier events were trimmed says so at the top", () => {
  expect(pagingNote(trimmed)).toBe(TRIMMED_EARLIER);
  expect(TRIMMED_EARLIER).toBe("Older events were removed (session_log_mb)");
});

test("a page saying trimmed while more remain keeps paging back", () => {
  expect(pageArrived(pagingAsked(more), page(true, [3], "s1", true))).toEqual({
    ...more,
    oldest: 3,
  });
});

test("an untrimmed last page ends the paging with no note", () => {
  const ended = pageArrived(pagingAsked(more), page(false, [3])) as Paging;

  expect(pagingNote(ended)).toBeNull();
});

test("nothing earlier is asked for once paging reaches trimmed events", () => {
  expect(earlierRequest(trimmed, "key")).toBeNull();
  expect(earlierRequest(trimmed, "scroll")).toBeNull();
  expect(pagingAsked(trimmed)).toBe(trimmed);
});
