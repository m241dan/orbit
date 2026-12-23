export const SHORTCUTS_TITLE = "Keyboard shortcuts";

export const CLOSE_SHORTCUTS_LABEL = "Close";

export const SHORTCUTS_NOTE =
  "Browsers keep ctrl+t, ctrl+w and ctrl+n, so those keys are alt+t, alt+w and alt+n here.";

export const SHORTCUTS_HINT = { before: "Press", key: "?", after: "for shortcuts" } as const;

export const SHORTCUTS_FILTER_LABEL = "Filter…";

export const NO_SHORTCUTS = "No key matches.";

export interface ShortcutEntry {
  readonly keys: readonly string[];
  readonly description: string;
}

export interface ShortcutGroup {
  readonly title: string;
  readonly entries: readonly ShortcutEntry[];
}

function entry(keys: string, description: string): ShortcutEntry {
  return { keys: keys.split(" "), description };
}

const MOVES = "j down k up";

const GROUPS: readonly ShortcutGroup[] = [
  {
    title: "Moving",
    entries: [
      entry("h j k l", "Move between areas"),
      entry("i", "Type a message"),
      entry("tab shift+tab", "Next / previous tab"),
      entry("alt+t", "Conversational roles"),
      entry("t", "Hide thinking"),
      entry("ctrl+b", "Toggle side panel"),
      entry("alt+b", "Collapse nav"),
      entry("ctrl+p", "Sessions"),
      entry("alt+w", "Workspaces"),
      entry("ctrl+k", "Reports"),
      entry("?", "Keyboard shortcuts"),
      entry("ctrl+c", "Copy the selection"),
    ],
  },
  {
    title: "Running",
    entries: [
      entry("ctrl+r", "Run tasks"),
      entry("ctrl+s", "Stop run"),
      entry("ctrl+x", "Stop turn"),
      entry("alt+n", "Reset role"),
      entry("ctrl+f", "Release merge hold"),
      entry("ctrl+g", "Super review"),
      entry("ctrl+d", "Knowledge review"),
      entry("ctrl+u", "Knowledge sweep"),
      entry("ctrl+a", "Update overview"),
    ],
  },
  {
    title: "Settings and lists",
    entries: [
      entry("ctrl+o", "Model"),
      entry("ctrl+l", "New tasks' tools"),
      entry("ctrl+y", "Effort"),
      entry("ctrl+e", "Planner depth"),
      entry("u", "Usage by role"),
    ],
  },
  {
    title: "Conversation",
    entries: [
      entry("enter", "Activate, expand or inspect"),
      entry(MOVES, "Move the mark"),
      entry("esc", "Leave, or follow the latest output"),
      entry("enter", "Send the prompt"),
      entry("shift+enter", "Nothing: newlines are only pasted"),
      entry("esc", "Leave the prompt"),
    ],
  },
  {
    title: "Flow",
    entries: [
      entry("alt+v", "Conversation / Flow"),
      entry("1", "Orbital"),
      entry("2", "Metro"),
      entry("3", "Trace"),
      entry("j k", "Step the selection"),
      entry("enter", "Show it in the side panel"),
      entry("v", "2D / 3D"),
    ],
  },
  {
    title: "Detail pane",
    entries: [
      entry("J K", "Scroll it from the conversation"),
      entry("tab", "Select it"),
      entry("j k", "Scroll it"),
      entry("y", "Copy the call"),
      entry("esc", "Leave, or close it"),
    ],
  },
  {
    title: "Task list",
    entries: [
      entry("enter", "Activate, or edit the task"),
      entry(MOVES, "Move the highlight"),
      entry("a", "Accept draft"),
      entry("x", "Remove task"),
      entry("f", "Why it ended"),
      entry("L", "Cycle lanes"),
      entry("esc", "Leave, or let go"),
    ],
  },
  {
    title: "Agents",
    entries: [entry("enter", "Activate the pane"), entry("c", "Cancel the agent's work")],
  },
  {
    title: "Pickers",
    entries: [
      entry(MOVES, "Move the highlight"),
      entry("enter", "Pick the highlighted row"),
      entry("r", "Rename the session"),
      entry("x", "Remove the workspace or delete the session"),
      entry("l h", "List the directory, or the one above"),
      entry("a", "Add the directory"),
      entry(".", "Show hidden directories"),
      entry("/", "Type a path or URL"),
      entry("tab", "Complete the path"),
      entry("esc", "Close, or go back"),
    ],
  },
  {
    title: "Batches",
    entries: [
      entry("enter", "Attach to the repository's session"),
      entry("s", "Halt the batch, letting phases finish"),
      entry("S", "Halt the batch now"),
      entry("r", "Resume the batch"),
      entry("x", "Delete the batch"),
      entry("enter", "Start a batch from files"),
    ],
  },
  {
    title: "Reports",
    entries: [
      entry("enter", "Show the report"),
      entry("y", "Copy the report"),
      entry("x", "Delete the report"),
      entry("esc", "Close, or go back to the list"),
    ],
  },
  {
    title: "Dialogs",
    entries: [
      entry("y", "Confirm"),
      entry("n esc", "Cancel"),
      entry("a", "Allow the request"),
      entry("h", "Allow consultations for the hour"),
      entry("d", "Deny the request"),
      entry("enter", "Try again, or make the session active"),
      entry("tab shift+tab", "Next / previous field"),
      entry("ctrl+s", "Save the task"),
      entry("esc", "Close without saving"),
    ],
  },
];

/** Each key of `docs/web/keys.md`'s table is among them, and `?` itself. */
export function listShortcutGroups(): readonly ShortcutGroup[] {
  return GROUPS;
}

function isMatching(shortcut: ShortcutEntry, text: string): boolean {
  const named = [...shortcut.keys, shortcut.description].map((part) => part.toLowerCase());
  return named.some((part) => part.includes(text));
}

export function filterShortcutGroups(
  groups: readonly ShortcutGroup[],
  text: string,
): ShortcutGroup[] {
  const wanted = text.trim().toLowerCase();
  return groups
    .map((group) => ({
      ...group,
      entries: group.entries.filter((shortcut) => isMatching(shortcut, wanted)),
    }))
    .filter((group) => group.entries.length > 0);
}

const COLUMNS = 3;

/**
 * Balanced by entry count: a group goes to the column its middle entry falls in, but never right
 * of its own place, nor more than one column right of the group before, so no column is skipped.
 */
export function splitShortcutColumns(groups: readonly ShortcutGroup[]): ShortcutGroup[][] {
  const sizes = groups.map((group) => group.entries.length);
  const total = Math.max(
    sizes.reduce((sum, size) => sum + size, 0),
    1,
  );
  const middles = sizes.map(
    (size, index) => sizes.slice(0, index).reduce((sum, before) => sum + before, 0) + size / 2,
  );
  const cuts = middles.map((middle) => Math.floor((middle * COLUMNS) / total));
  const cutsAtMostOnePastThePlaceBefore = cuts.map((_, index) =>
    Math.min(index, ...cuts.slice(0, index + 1).map((cut, before) => cut + index - before)),
  );
  return Array.from({ length: COLUMNS }, (_, column) =>
    groups.filter((_, index) => cutsAtMostOnePastThePlaceBefore[index] === column),
  );
}
