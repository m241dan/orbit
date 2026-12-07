/** Following the offer of a freed repository: asking, answering, and asking again. */

import { answerTakeover, followOffer, NO_TAKEOVER, refuseTakeover } from "./takeover";

test("a Snapshot saying the repository is offered asks about it", () => {
  expect(followOffer(true)).toBe("asking");
});

test("a Snapshot saying nothing is offered settles the offer", () => {
  expect(followOffer(false)).toBe(NO_TAKEOVER);
});

test("answering the modal awaits the answer's outcome", () => {
  expect(answerTakeover("asking")).toBe("answered");
});

test("answering with no offer asked about changes nothing", () => {
  expect(answerTakeover(NO_TAKEOVER)).toBe(NO_TAKEOVER);
});

test("a refused answer asks again", () => {
  expect(refuseTakeover("answered")).toBe("asking");
});

test("a refused answer once the offer settled asks nothing", () => {
  expect(refuseTakeover(NO_TAKEOVER)).toBe(NO_TAKEOVER);
});
