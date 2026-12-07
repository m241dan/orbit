/** Following a storage halt: halting, closing its modal and reading a Snapshot's. */

import { closeHaltModal, findHaltModal, haltStorage, NOT_HALTED, readHalt } from "./halt";

test("a halt opens its modal on its explanation", () => {
  expect(findHaltModal(haltStorage("Disk full."))).toBe("Disk full.");
});

test("closing the modal keeps the session halted", () => {
  const closed = closeHaltModal(haltStorage("Disk full."));

  expect(closed).toEqual({ kind: "halted", explanation: "Disk full.", modal: "closed" });
  expect(findHaltModal(closed)).toBeNull();
});

test("closing the modal while running leaves it running", () => {
  expect(closeHaltModal(NOT_HALTED)).toBe(NOT_HALTED);
  expect(findHaltModal(NOT_HALTED)).toBeNull();
});

test.each([null, undefined])("a Snapshot whose storage_halt is %s isn't halted", (storageHalt) => {
  expect(readHalt(storageHalt)).toBe(NOT_HALTED);
});

test("a Snapshot's storage_halt halts the session on its explanation", () => {
  expect(readHalt("Disk full.")).toEqual(haltStorage("Disk full."));
});
