import { expect, test } from "@playwright/test";
import type { TaskState } from "../src/protocol";
import { viewSession } from "./support/journey";

const TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "Add a flag" } },
  { id: "12", status: "draft", task: { prompt: "Tidy the docs" } },
];

test("a task added with the keyboard from the clicked list appears once sent, edits by a second click, a accepts and x removes", {
  tag: ["@key:enter", "@key:j", "@key:tab", "@key:down", "@key:k", "@key:a", "@key:x"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "settings_changed",
    settings: { workspace_level: "write" },
    model_choices: ["opus", "sonnet"],
    model_ids: { opus: "claude-opus-5-5" },
  });
  plane.push({ type: "tasks_changed", tasks: TASKS });
  const list = page.getByRole("region", { name: /^Task list/ });
  const newTask = list.getByRole("button", { name: "New task" });
  await expect(list.getByRole("listitem")).toHaveCount(2);

  await list.getByRole("listitem").first().getByText("Add a flag").click();
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(newTask).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("Enter");
  const editor = page.getByRole("dialog", { name: "New task" });
  await expect(editor.getByLabel("Title")).toBeFocused();
  await expect(editor.getByRole("radio", { name: "write", exact: true })).toBeChecked();
  await page.keyboard.type("Audit the parser");
  await page.keyboard.press("Tab");
  await page.keyboard.type("Look for stray commas.");
  await page.keyboard.press("Tab");
  await expect(editor.getByRole("radio", { name: "Coder · work" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.type("python, layers");
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowDown");
  await expect(editor.getByLabel("Model")).toHaveValue("opus");
  await page.keyboard.press("Enter");

  const added = await plane.next("add_task");
  expect(added.payload).toEqual({
    type: "add_task",
    task: {
      prompt: "Audit the parser\n\nLook for stray commas.",
      role: "coder",
      settings: { model: "opus", workspace_level: "write", web: true, effort: null },
      skills: ["python", "layers"],
    },
  });
  await expect(editor).toBeHidden();
  plane.push({ type: "tasks_changed", tasks: [...TASKS, { id: "13", task: added.payload.task }] });
  const row = list.getByRole("listitem").filter({ hasText: "Audit the parser" });
  await expect(row).toContainText("13 Audit the parser");

  await row.getByText("Audit the parser").click();
  await expect(row).toHaveAttribute("aria-current", "true");
  await row.getByText("Audit the parser").click();
  const editing = page.getByRole("dialog", { name: "Edit task" });
  await expect(editing.getByLabel("Title")).toHaveValue("Audit the parser");
  await page.keyboard.press("End");
  await page.keyboard.type(" again");
  await page.keyboard.press("Enter");
  const edited = await plane.next("edit_task");
  expect(edited.payload).toMatchObject({
    task_id: "13",
    task: { prompt: "Audit the parser again\n\nLook for stray commas." },
  });
  await expect(editing).toBeHidden();

  await page.keyboard.press("k");
  await page.keyboard.press("a");
  const accepted = await plane.next("accept_task");
  expect(accepted.payload).toEqual({ type: "accept_task", task_id: "12" });
  plane.refuse(accepted.command_id, "Task '12' isn't a draft.");
  const conversation = page.getByRole("region", { name: /^Conversation/ });
  await expect(conversation.locator(".notice.error")).toHaveText("Task '12' isn't a draft.");
  await expect(list.getByRole("status")).toHaveCount(0);
  await page.keyboard.press("k");
  await page.keyboard.press("x");
  expect((await plane.next("remove_task")).payload).toEqual({ type: "remove_task", task_id: "7" });
});

test("at 1440×900 the editor heads a task by its id and status, and keeps Effort on one row", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [
      { id: "11", status: "draft", edited: true, proposed_by: "planner", task: { prompt: "Tidy" } },
    ],
  });
  const list = page.getByRole("region", { name: /^Task list/ });
  const title = list.getByRole("listitem").filter({ hasText: "Tidy" }).getByText("Tidy");
  await title.click();
  await title.click();

  const editor = page.getByRole("dialog", { name: "Edit task 11" });
  await expect(editor.locator(".dialog-head p")).toHaveText("Draft · edited by planner");
  const effort = editor.getByRole("radiogroup", { name: "Effort" });
  await expect(effort.getByRole("radio")).toHaveCount(6);
  const tops = await effort
    .locator("label")
    .evaluateAll((labels) => labels.map((label) => label.getBoundingClientRect().top));
  expect(new Set(tops).size).toBe(1);
});

test("on a phone, editing a brief task loads its whole prompt first, and saving keeps it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const plane = await viewSession(page);
  const brief: TaskState = {
    id: "7",
    status: "completed",
    brief: true,
    task: { prompt: "Add a flag" },
  };
  plane.push({ type: "tasks_changed", tasks: [brief] });
  await page.getByRole("button", { name: "Toggle sidebar" }).click();
  const list = page.getByRole("region", { name: /^Task list/ });
  const title = list.getByRole("listitem").getByText("Add a flag");
  await title.click();
  await title.click();

  expect((await plane.next("show_task")).payload).toMatchObject({ session: "s1", task: "7" });
  await expect(list.getByRole("status")).toHaveText("Loading task 7…");
  const editor = page.getByRole("dialog", { name: "Edit task 7" });
  await expect(editor).toBeHidden();
  const whole = { ...brief, brief: false, task: { prompt: "Add a flag\n\nIt says how fast." } };
  plane.push({ type: "task_shown", session: "s1", task: whole });

  await expect(editor.getByLabel("Prompt")).toHaveValue("It says how fast.");
  await editor.getByRole("button", { name: "Save" }).click();
  const edited = await plane.next("edit_task");
  expect(edited.payload).toMatchObject({ task: { prompt: "Add a flag\n\nIt says how fast." } });
});
