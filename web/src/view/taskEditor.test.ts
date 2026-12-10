/** The task editor's rules, as `orbit.tui.view.task_editor`'s tests hold them. */

import type { AgentEntry, TaskState } from "../protocol";
import {
  applyRoleDefaults,
  joinPrompt,
  joinSkills,
  labelEffort,
  labelModelOption,
  labelRole,
  listModelOptions,
  listRoleOptions,
  listTaskRoles,
  readSettings,
  readSkillNames,
  splitPrompt,
  startNewSettings,
  type TaskSettings,
  titleEditor,
  wordEditorSubtitle,
} from "./taskEditor";

const PLANNER: AgentEntry = {
  name: "planner",
  label: "Planner",
  conversational: true,
  lane: "planner",
};
const CODER: AgentEntry = { name: "coder", label: "Coder", conversational: false };
const SECURITY: AgentEntry = {
  name: "security",
  label: "security",
  conversational: false,
  lane: "security",
  effort: "high",
};
const AGENTS = [PLANNER, CODER, SECURITY];

const DEFAULTS: TaskSettings = { model: null, workspace_level: "read", web: true, effort: null };

test("the editor is titled for a new task or one being edited", () => {
  expect([titleEditor(null), titleEditor("11")]).toEqual(["New task", "Edit task 11"]);
});

const TIDY = { prompt: "Tidy" };

test.each<[string, TaskState, string]>([
  [
    "a draft the planner edited",
    { id: "11", status: "draft", edited: true, proposed_by: "planner", task: TIDY },
    "Draft · edited by planner",
  ],
  ["an unedited draft", { id: "11", status: "draft", task: TIDY }, "Draft"],
  ["a task that gave up", { id: "11", status: "gave_up", edited: true, task: TIDY }, "Gave up"],
  ["a task saying no status", { id: "11", task: TIDY }, "Pending"],
])("the editor's subtitle for %s reads its status and editor", (_, state, subtitle) => {
  expect(wordEditorSubtitle(state)).toBe(subtitle);
});

test("settings the wire leaves out read as a peer's defaults", () => {
  expect(readSettings()).toEqual(DEFAULTS);
  expect(
    readSettings({ model: "opus", workspace_level: "shell", web: false, effort: "max" }),
  ).toEqual({ model: "opus", workspace_level: "shell", web: false, effort: "max" });
});

test("a new task starts with the session's settings, its effort unset", () => {
  expect(startNewSettings({ model: "opus", workspace_level: "shell", effort: "max" })).toEqual({
    model: "opus",
    workspace_level: "shell",
    web: true,
    effort: null,
  });
  expect(startNewSettings(undefined)).toEqual(DEFAULTS);
});

test("a role's defaults fill the settings but the fields picked", () => {
  const settings: TaskSettings = {
    model: "opus",
    workspace_level: "none",
    web: false,
    effort: "low",
  };
  expect(applyRoleDefaults(settings, SECURITY, [])).toEqual({ ...DEFAULTS, effort: "high" });
  expect(applyRoleDefaults(settings, SECURITY, ["model", "effort"])).toEqual({
    model: "opus",
    workspace_level: "read",
    web: true,
    effort: "low",
  });
});

test("a role's defaults set its web access beside a level picked", () => {
  const role = { ...CODER, workspace_level: "write" as const, web: false };
  const settings: TaskSettings = { ...DEFAULTS, workspace_level: "none" };
  expect(applyRoleDefaults(settings, role, ["workspace_level"])).toEqual({
    ...DEFAULTS,
    workspace_level: "none",
    web: false,
  });
});

test.each([
  ["", ["", ""]],
  ["Fix it", ["Fix it", ""]],
  ["Fix it\n\n\n  indented\nmore  \n\n", ["Fix it", "  indented\nmore"]],
  ["Fix it\n \n", ["Fix it", ""]],
])("a prompt splits into its title and body: %j", (prompt, parts) => {
  expect(splitPrompt(prompt)).toEqual(parts);
});

test.each([
  [" Fix it ", "", "Fix it"],
  ["Fix it", "\n\n  body\n", "Fix it\n\n  body"],
  ["Fix it", " \n ", "Fix it"],
])("the title %j and body %j join into the prompt saved", (title, body, prompt) => {
  expect(joinPrompt(title, body)).toBe(prompt);
});

test("skills show comma-separated, and read back trimmed, each once, in order", () => {
  expect(joinSkills(["python", "application"])).toBe("python, application");
  expect(joinSkills([])).toBe("");
  expect(readSkillNames(" python ,application,, python ")).toEqual(["python", "application"]);
  expect(readSkillNames("  ")).toEqual([]);
});

test("the roles offered are the agents that aren't conversational, shown with their lanes", () => {
  expect(listTaskRoles(AGENTS)).toEqual([CODER, SECURITY]);
  expect(listRoleOptions(AGENTS, "coder")).toEqual([
    { name: "coder", label: "Coder · work" },
    { name: "security", label: "security · security" },
  ]);
  expect(
    labelRole({ ...CODER, name: "helper", label: "helper", lane: "helper", personal: true }),
  ).toBe("helper · helper · personal");
});

test("a role not offered shows by its name after those that are", () => {
  expect(listRoleOptions([], "ghost")).toEqual([{ name: "ghost", label: "ghost" }]);
});

test("a model option lists its alias, then the id it resolves to, if any", () => {
  expect(labelModelOption({ model: "fast", label: "fast", id: "claude-haiku-5-5" })).toBe(
    "fast  claude-haiku-5-5",
  );
  expect(labelModelOption({ model: null, label: "default", id: null })).toBe("default");
});

test("the model options are the default, the choices with their ids, then a custom model", () => {
  const ids = { fast: "claude-haiku-5-5", opus: "opus" };
  expect(listModelOptions(["fast", "opus", "sonnet"], ids, "custom")).toEqual([
    { model: null, label: "default", id: null },
    { model: "fast", label: "fast", id: "claude-haiku-5-5" },
    { model: "opus", label: "opus", id: null },
    { model: "sonnet", label: "sonnet", id: null },
    { model: "custom", label: "custom", id: null },
  ]);
  expect(listModelOptions(["fast"], {}, "fast")).toHaveLength(2);
  expect(listModelOptions([], {}, null)).toHaveLength(1);
});

test("effort shows its level, or unset", () => {
  expect([labelEffort(null), labelEffort("max")]).toEqual(["unset", "max"]);
});
