import { memo } from "react";
import type { Entry } from "../state/conversation";
import type { Collapse } from "../view/browsing";
import { findHeadingRole, readRequestLine } from "../view/timeline";
import {
  type CallResult,
  describeCallArgument,
  readCallResult,
  type ToolCall,
} from "../view/toolCalls";
import type { ToolGroup } from "../view/toolGroups";
import { Avatar } from "./EntryView";
import { Icon } from "./Icon";
import { StatusIcon } from "./StatusIcon";

/** What a group of tool calls is drawn with. */
interface GroupProps {
  readonly group: ToolGroup<Entry>;
  readonly collapse: Collapse;
  readonly mark: number | null;
  readonly roles: Readonly<Record<string, string>>;
  readonly onToggle: (id: number) => void;
}

/** The accessible name of the list of a group's requests to orbit. */
export const REQUESTS_LABEL = "Requests to orbit";

/**
 * A group of tool calls, `orbit.css`'s `.tools`, left out while it holds none: its head, a caret
 * before how many tool calls it holds and its tools by count, a click on which goes to
 * `onToggle`; then, while it's expanded, one line per tool call, the one marked by `mark`
 * selected. Its requests to orbit follow the box as `.request` lines, shown however it's
 * collapsed, each naming its agent by its role among `roles`. It renders again only when one of
 * its entries is a new object, or its collapse, its mark or another prop changes, so a call
 * finishing re-renders only its group, and of the group only that call's line.
 */
export const ToolGroupView = memo(function ToolGroupView({
  group,
  collapse,
  mark,
  roles,
  onToggle,
}: GroupProps) {
  const expanded = collapse === "expanded";
  const lines = (entries: readonly Entry[]) =>
    entries.map((entry) => (
      <CallRow
        key={entry.id}
        entry={entry}
        call={entry.call as ToolCall}
        marked={entry.id === mark}
        role={findHeadingRole(entry.agent, entry.speaker, roles)}
      />
    ));
  return (
    <>
      {group.calls.length === 0 ? null : (
        <li className="tools">
          <button
            type="button"
            className="tools-head"
            aria-expanded={expanded}
            onClick={() => onToggle(group.id)}
          >
            <Icon name="CARET" /> {group.summary.calls}{" "}
            <span className="tools-names">{group.summary.tools}</span>
          </button>
          {expanded ? (
            <div role="listbox" aria-label={group.summary.calls}>
              {lines(group.calls)}
            </div>
          ) : null}
        </li>
      )}
      {group.requests.length === 0 ? null : (
        <li className="requests">
          <div role="listbox" aria-label={REQUESTS_LABEL}>
            {lines(group.requests)}
          </div>
        </li>
      )}
    </>
  );
}, isSameGroup);

/** Whether `before` and `after` draw the same group: the same entries, mark and props. */
function isSameGroup(before: GroupProps, after: GroupProps): boolean {
  const props = ["collapse", "roles", "onToggle"] as const;
  return (
    isSameEntries(before.group.entries, after.group.entries) &&
    findMarkIn(before) === findMarkIn(after) &&
    props.every((prop) => before[prop] === after[prop])
  );
}

/** Whether `before` and `after` hold the very same entries, in the same order. */
function isSameEntries(before: readonly Entry[], after: readonly Entry[]): boolean {
  return before.length === after.length && before.every((entry, index) => entry === after[index]);
}

/** The mark `props` hold, if it's on a call of their group. */
function findMarkIn(props: GroupProps): number | null {
  return props.mark !== null && props.group.ids.includes(props.mark) ? props.mark : null;
}

/** What a call's line is drawn with: its entry, its call, whether it's marked, and its agent's role. */
interface RowProps {
  readonly entry: Entry;
  readonly call: ToolCall;
  readonly marked: boolean;
  readonly role: string;
}

/**
 * `entry`'s `call` as its line, selected while it's `marked`: a request to orbit as a `.request`
 * line, any other call as a `.tool` line. Its `data-entry` lets a click on it mark it.
 */
const CallRow = memo(function CallRow({ entry, call, marked, role }: RowProps) {
  if (call.kind === "request") {
    return <RequestRow entry={entry} call={call} marked={marked} role={role} />;
  }
  return (
    <div role="option" className="tool" data-entry={entry.id} aria-selected={marked} tabIndex={-1}>
      <span className="name">{call.name}</span>{" "}
      <span className="arg">{describeCallArgument(call.name, call.args)}</span>{" "}
      <Result result={readCallResult(call)} />
    </div>
  );
});

/**
 * A request to orbit as its line, as `readRequestLine` words it: its agent's avatar, who asked
 * orbit, the tool, then `waiting…` behind a running icon, or orbit's reply's first line.
 */
function RequestRow({ entry, call, marked, role }: RowProps) {
  const line = readRequestLine(entry, call);
  const reply = line.reply;
  return (
    <div
      role="option"
      className="request"
      data-entry={entry.id}
      aria-selected={marked}
      tabIndex={-1}
    >
      <Avatar role={role} />
      {line.words} <span className="orbit-tool">{line.tool}</span>{" "}
      {reply.tone === "running" ? <StatusIcon status="running" /> : null}
      <span className={reply.tone === "err" ? "reply err" : "reply"}>{reply.words}</span>
    </div>
  );
}

/** A call's result: a running icon, lines added and removed, or its words in its tone. */
function Result({ result }: { readonly result: CallResult }) {
  switch (result.tone) {
    case "running":
      return <StatusIcon status="running" />;
    case "change":
      return (
        <span className="result">
          <span className="add">+{result.added}</span>
          {result.removed === null ? null : (
            <>
              {" "}
              <span className="del">−{result.removed}</span>
            </>
          )}
        </span>
      );
    case "plain":
      return <span className="result">{result.words}</span>;
    default:
      return <span className={`result ${result.tone}`}>{result.words}</span>;
  }
}
