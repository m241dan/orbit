import type { HistoryPage, Snapshot } from "../protocol";
import {
  askEarlier,
  findEarlier,
  losePaging,
  NO_PAGING,
  type Paging,
  pagingNote,
  readPaging,
  rebasePaging,
  receivePage,
  refusePaging,
  reopenPaging,
  requestEarlier,
} from "./history";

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

function page(more: boolean, seqs: number[], session = "s1", trimmed = false): HistoryPage {
  const events = seqs.map((seq) => ({ seq, session, payload: { type: "notice", text: "hi" } }));
  return { type: "history_page", session, more, trimmed, events } as HistoryPage;
}

const more: Paging = { kind: "more", session: "s1", oldest: 7 };

const trimmed = receivePage(askEarlier(more), page(false, [3], "s1", true)) as Paging;

test("a snapshot's transcript pages back from its oldest event, and an empty one doesn't", () => {
  expect(readPaging(snapshot(7, 8))).toEqual(more);
  expect(readPaging(snapshot())).toEqual(NO_PAGING);
});

test("the request asks for 200 events before the oldest shown", () => {
  expect(requestEarlier(more, "key", null)).toEqual({
    type: "history",
    session: "s1",
    before_seq: 7,
    limit: 200,
  });
});

test("nothing is asked while a page loads or none remain", () => {
  expect(requestEarlier(askEarlier(more), "key", null)).toBeNull();
  expect(requestEarlier(NO_PAGING, "key", null)).toBeNull();
});

test("after a refusal the key asks again, but scrolling doesn't", () => {
  const refused = refusePaging(askEarlier(more), "locked");

  expect(requestEarlier(refused, "key", null)?.before_seq).toBe(7);
  expect(requestEarlier(refused, "scroll", null)).toBeNull();
  expect(askEarlier(refused).kind).toBe("loading");
});

test("asking with nothing to ask for, or a refusal of nothing loading, changes nothing", () => {
  expect(askEarlier(NO_PAGING)).toBe(NO_PAGING);
  expect(refusePaging(more, "locked")).toBe(more);
});

test("a page whose request was lost may be asked for again, and other pagings are kept", () => {
  expect(losePaging(askEarlier(more))).toEqual(more);
  expect(losePaging(NO_PAGING)).toBe(NO_PAGING);
});

test("a page pages back from its oldest event while more remain", () => {
  expect(receivePage(askEarlier(more), page(true, [3, 5]))).toEqual({ ...more, oldest: 3 });
});

test("a page with no more, or with no events, ends the paging", () => {
  expect(receivePage(askEarlier(more), page(false, [3]))).toEqual(NO_PAGING);
  expect(receivePage(askEarlier(more), page(true, []))).toEqual(NO_PAGING);
});

test("a page not waited for, or of another session, is no answer", () => {
  expect(receivePage(more, page(true, [3]))).toBeNull();
  expect(receivePage(askEarlier(more), page(true, [3], "s2"))).toBeNull();
});

test("the note says a page loads, or why it was refused, and nothing otherwise", () => {
  expect(pagingNote(askEarlier(more))).toBe("Loading earlier messages…");
  expect(pagingNote(refusePaging(askEarlier(more), "locked"))).toBe("locked");
  expect(pagingNote(more)).toBeNull();
});

test("earlier messages can be loaded while more may remain, and after a refusal", () => {
  expect(findEarlier(more)).toBe("ready");
  expect(findEarlier(refusePaging(askEarlier(more), "locked"))).toBe("ready");
  expect(findEarlier(askEarlier(more))).toBe("loading");
  expect(findEarlier(NO_PAGING)).toBeNull();
  expect(findEarlier(trimmed)).toBeNull();
});

test("a last page saying earlier events were trimmed says so at the top", () => {
  expect(pagingNote(trimmed)).toBe("Older events were removed (session_log_mb)");
});

test("a page saying trimmed while more remain keeps paging back", () => {
  expect(receivePage(askEarlier(more), page(true, [3], "s1", true))).toEqual({
    ...more,
    oldest: 3,
  });
});

test("an untrimmed last page ends the paging with no note", () => {
  const ended = receivePage(askEarlier(more), page(false, [3])) as Paging;

  expect(pagingNote(ended)).toBeNull();
});

test("nothing earlier is asked for once paging reaches trimmed events", () => {
  expect(requestEarlier(trimmed, "key", null)).toBeNull();
  expect(requestEarlier(trimmed, "scroll", null)).toBeNull();
  expect(askEarlier(trimmed)).toBe(trimmed);
});

test("dropping the oldest entries pages back from the oldest event still shown", () => {
  expect(reopenPaging(more, "s1", 40)).toEqual({ ...more, oldest: 40 });
  expect(reopenPaging(NO_PAGING, "s1", 40)).toEqual({ ...more, oldest: 40 });
  expect(reopenPaging(trimmed, "s1", 40)).toEqual({ ...more, oldest: 40 });
});

test("dropping entries while a page loads ignores the page, which would leave a gap", () => {
  const reopened = reopenPaging(askEarlier(more), "s1", 40);

  expect(reopened).toEqual({ ...more, oldest: 40 });
  expect(receivePage(reopened, page(true, [5, 6]))).toBeNull();
});

test("dropping entries after a refusal keeps it, asking from the oldest event still shown", () => {
  const refused = refusePaging(askEarlier(more), "link down");

  expect(reopenPaging(refused, "s1", 40)).toEqual({ ...refused, oldest: 40 });
});

test("dropping entries no event added, or viewing no session, leaves the paging as it was", () => {
  expect(reopenPaging(trimmed, "s1", null)).toBe(trimmed);
  expect(reopenPaging(trimmed, null, 40)).toBe(trimmed);
});

test("a role's request asks for that role's events alone", () => {
  expect(requestEarlier(more, "key", "planner")).toEqual({
    type: "history",
    session: "s1",
    before_seq: 7,
    limit: 200,
    role: "planner",
  });
});

test("a role's tab whose paging ended untrimmed says it has no earlier messages", () => {
  expect(pagingNote(NO_PAGING, "planner")).toBe("No earlier planner messages");
  expect(pagingNote(trimmed, "planner")).toBe("Older events were removed (session_log_mb)");
  expect(pagingNote(more, "planner")).toBeNull();
});

test("rebasing asks from the given event while it may ask, and changes nothing otherwise", () => {
  const refused = refusePaging(askEarlier(more), "locked");

  expect(rebasePaging(more, 3)).toEqual({ ...more, oldest: 3 });
  expect(rebasePaging(refused, 3)).toEqual({ ...refused, oldest: 3 });
  expect(rebasePaging(more, null)).toBe(more);
  expect(rebasePaging(askEarlier(more), 3)).toEqual(askEarlier(more));
  expect(rebasePaging(NO_PAGING, 3)).toBe(NO_PAGING);
});

test("rebasing never moves where paging asks from to a later event", () => {
  const refused = refusePaging(askEarlier(more), "locked");

  expect(rebasePaging(more, 9)).toBe(more);
  expect(rebasePaging(more, 7)).toBe(more);
  expect(rebasePaging(refused, 9)).toBe(refused);
});

test("a transcript cut short by size still pages back from its oldest event", () => {
  const paging = readPaging(snapshot(900, 901, 902));

  expect(paging).toEqual({ kind: "more", session: "s1", oldest: 900 });
  expect(requestEarlier(paging, "key", null)).toEqual({
    type: "history",
    session: "s1",
    before_seq: 900,
    limit: 200,
  });
});

test("a page of one event saying more remain pages back from that event", () => {
  const loading = askEarlier({ kind: "more", session: "s1", oldest: 900 });
  const paging = receivePage(loading, page(true, [850])) as Paging;

  expect(paging).toEqual({ kind: "more", session: "s1", oldest: 850 });
  expect(requestEarlier(paging, "scroll", null)?.before_seq).toBe(850);
});

test("a short page saying no more remain ends the paging", () => {
  const loading = askEarlier({ kind: "more", session: "s1", oldest: 900 });

  expect(receivePage(loading, page(false, [850, 851]))).toEqual(NO_PAGING);
});
