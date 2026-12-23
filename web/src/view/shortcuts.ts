/** The shortcut sheet's list: every key of `docs/web/keys.md`'s table, by group, and its filter. */

/** The title of the sheet `?` opens. */
export const SHORTCUTS_TITLE = "Keyboard shortcuts";

/** The label of the sheet's close button. */
export const CLOSE_SHORTCUTS_LABEL = "Close";

/** What the sheet says under its title. */
export const SHORTCUTS_NOTE =
  "Browsers keep ctrl+t, ctrl+w and ctrl+n, so those keys are alt+t, alt+w and alt+n here.";

/** The composer note's hint at the sheet: the words `before` and `after` the `key` that opens it. */
export const SHORTCUTS_HINT = { before: "Press", key: "?", after: "for shortcuts" } as const;

/** The label of the sheet's filter box, and its placeholder. */
export const SHORTCUTS_FILTER_LABEL = "Filter…";

/** What the sheet says when its filter keeps no key. */
export const NO_SHORTCUTS = "No key matches.";

/** A key the sheet lists: its keys, as the keys table names them, and what they do. */
export interface ShortcutEntry {
  readonly keys: readonly string[];
  readonly description: string;
}

/** A group of keys on the sheet, under its title. */
export interface ShortcutGroup {
  readonly title: string;
  readonly entries: readonly ShortcutEntry[];
}

/** An entry for `keys`, written as one string of names split by spaces, doing `description`. */
function entry(keys: string, description: string): ShortcutEntry {
  return { keys: keys.split(" "), description };
}

/** The moves of a list or a pane: `j`, `down`, `k` and `up`. */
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

/**
 * The groups of the shortcut sheet: Moving, Running, Settings and lists, Conversation, Flow,
 * Detail pane, Task list, Agents, Pickers, Batches, Reports and Dialogs, each key of
 * `docs/web/keys.md`'s table among them, and `?` itself.
 */
export function listShortcutGroups(): readonly ShortcutGroup[] {
  return GROUPS;
}

/** Whether `shortcut`'s keys or description contain `text`, lower-cased. */
function isMatching(shortcut: ShortcutEntry, text: string): boolean {
  const named = [...shortcut.keys, shortcut.description].map((part) => part.toLowerCase());
  return named.some((part) => part.includes(text));
}

/**
 * The `groups` keeping only the entries whose key or description contains `text`, whatever its
 * case, and none of the groups left empty.
 */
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

/** The number of columns the sheet lays its groups in. */
const COLUMNS = 3;

/**
 * The `groups` split into the sheet's three columns, in order, each column a contiguous run of
 * whole groups, balanced by entry count: a group goes to the column its middle entry falls in
 * when the entries are laid end to end and cut in three, but never further right than its own
 * place, so a few groups fill the first columns, nor more than one column right of the group
 * before it, so no column before a filled one is left empty.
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
  // Each place is the least of its own index and, for each group up to it, that group's cut
  // plus the steps between them: the cuts with each place at most one past the place before.
  const places = cuts.map((_, index) =>
    Math.min(index, ...cuts.slice(0, index + 1).map((cut, before) => cut + index - before)),
  );
  return Array.from({ length: COLUMNS }, (_, column) =>
    groups.filter((_, index) => places[index] === column),
  );
}
