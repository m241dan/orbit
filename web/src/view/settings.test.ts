import {
  describeSettings,
  listMenu,
  NO_DEPTH,
  type Offer,
  PICKER_KEYS_BY_KIND,
  PICKER_NAMES,
  pickDepth,
  pickSetting,
  readDepth,
} from "./settings";
import { readSettings } from "./taskEditor";

const OFFER: Offer = {
  settings: { model: "fast", workspace_level: "write", web: false, effort: "xhigh" },
  choices: ["fast", "opus"],
  ids: { fast: "claude-haiku-5-5", opus: "opus" },
  depth: NO_DEPTH,
};

test("the depth picker offers the default, then every depth but autonomous", () => {
  expect(listMenu("depth", OFFER).options.map(({ label }) => label)).toEqual([
    "default (behaviour)",
    "technical",
    "behaviour",
    "product",
    "auto",
  ]);
  expect([0, 1, 2, 3, 4, 5].map(pickDepth)).toEqual([
    null,
    "technical",
    "behaviour",
    "product",
    "auto",
    null,
  ]);
});

test("tools show the level, then web access", () => {
  expect(describeSettings({ workspace_level: "read" }, null).at(-1)?.value).toBe("read + web");
  expect(describeSettings({ workspace_level: "shell", web: false }, null).at(-1)?.value).toBe(
    "shell",
  );
});

test("the settings chips show the model, the effort and the depth only when given", () => {
  const chips = (settings: object, depth: "product" | null) =>
    describeSettings(settings, depth).map(({ label, value }) => `${label} ${value}`);

  expect(chips({}, null)).toEqual(["model default", "new tasks read + web"]);
  expect(chips({ model: "opus", effort: "low", web: false }, "product")).toEqual([
    "model opus",
    "effort low",
    "depth product",
    "new tasks read",
  ]);
});

test("each picker has its name and the key that opens it", () => {
  expect(PICKER_NAMES).toEqual({
    model: "Model",
    level: "New tasks' tools",
    effort: "Effort",
    depth: "Depth",
  });
  expect(PICKER_KEYS_BY_KIND).toEqual({
    model: "ctrl+o",
    level: "ctrl+l",
    effort: "ctrl+y",
    depth: "ctrl+e",
  });
});

test("the model picker offers the default and the choices, the id muted where it differs", () => {
  expect(listMenu("model", OFFER)).toEqual({
    title: "Model",
    options: [
      { label: "default", id: null },
      { label: "fast", id: "claude-haiku-5-5" },
      { label: "opus", id: null },
    ],
    current: 1,
  });
  expect(listMenu("model", { ...OFFER, settings: { model: "gone" } }).current).toBeNull();
});

test("the tool access and effort pickers open on the settings' own", () => {
  expect(listMenu("level", OFFER).current).toBe(2);
  expect(listMenu("effort", OFFER).options.map(({ label }) => label)).toEqual([
    "unset",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
  ]);
  expect(listMenu("effort", OFFER).current).toBe(4);
});

test("the depth picker's default names the depth in effect while none is picked", () => {
  const unpicked = listMenu("depth", { ...OFFER, depth: readDepth(null, "auto", "product") });
  expect(unpicked.options[0]?.label).toBe("default (auto)");
  expect(unpicked.current).toBe(0);
});

test("the depth picker's default names the default's depth once one is picked", () => {
  const picked = listMenu("depth", { ...OFFER, depth: readDepth("technical", "technical") });
  expect(picked.options[0]?.label).toBe("default (behaviour)");
  expect(picked.current).toBe(1);
});

test("an autonomous depth, which the picker doesn't offer, is no option", () => {
  expect(listMenu("depth", { ...OFFER, depth: readDepth("autonomous") }).current).toBeNull();
});

test("a depth the wire leaves out reads as the default's", () => {
  expect(readDepth()).toEqual(NO_DEPTH);
});

test("each pick changes its own setting, the rest kept", () => {
  const settings = OFFER.settings;
  const base = readSettings(settings);

  expect(pickSetting("model", settings, OFFER.choices, 0)).toEqual({ ...base, model: null });
  expect(pickSetting("model", settings, OFFER.choices, 2)).toEqual({ ...base, model: "opus" });
  expect(pickSetting("level", settings, [], 3)).toEqual({ ...base, workspace_level: "shell" });
  expect(pickSetting("effort", settings, [], 0)).toEqual({ ...base, effort: null });
});

test("an option past the picker's picks the default, or keeps the level", () => {
  const settings = OFFER.settings;
  const base = readSettings(settings);

  expect(pickSetting("model", settings, [], 5)).toEqual({ ...base, model: null });
  expect(pickSetting("level", settings, [], 5)).toEqual(base);
  expect(pickSetting("effort", settings, [], 9)).toEqual({ ...base, effort: null });
  expect([pickDepth(1), pickDepth(9)]).toEqual(["technical", null]);
});
