/** What pieces of a conversation read as. */

import { textLines } from "./transcript";

test("text's lines drop a last newline and the carriage returns before newlines", () => {
  expect(textLines("one\r\ntwo\n")).toEqual(["one", "two"]);
  expect(textLines("")).toEqual([]);
});
