/** The banners over the composer, and the order they show in. */

import { BANNER_TONES, listBanners } from "./banners";

const NONE = { link: null, halt: null, viewing: null, paused: null };

test("no condition shows no banner", () => {
  expect(listBanners(NONE)).toEqual([]);
});

test("several conditions show the link, the halt, the read-only view, then the pause", () => {
  const banners = listBanners({
    paused: "paused",
    viewing: "viewing",
    halt: "halted",
    link: "reconnecting",
  });

  expect(banners.map(({ kind }) => kind)).toEqual(["link", "halt", "viewing", "paused"]);
  expect(banners.map(({ text }) => text)).toEqual(["reconnecting", "halted", "viewing", "paused"]);
});

test("a condition alone shows only its banner", () => {
  expect(listBanners({ ...NONE, viewing: "viewing today" })).toEqual([
    { kind: "viewing", text: "viewing today" },
  ]);
});

test("the link and the pause warn, the halt is an error, and the read-only view is plain", () => {
  expect(BANNER_TONES).toEqual({ link: "warn", halt: "error", viewing: "plain", paused: "warn" });
});
