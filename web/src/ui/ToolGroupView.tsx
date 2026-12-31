import { memo } from "react";
import type { Entry } from "../state/conversation";
import type { Collapse } from "../view/browsing";
import { findHeadingRole, REQUESTS_LABEL, readRequestLine } from "../view/timeline";
import {
  type CallResult,
  describeCallArgument,
  type RequestReply,
  readCallResult,
  type ToolCall,
} from "../view/toolCalls";
import type { ToolGroup } from "../view/toolGroups";
import { Avatar } from "./EntryView";
import { Icon } from "./Icon";
import { StatusIcon } from "./StatusIcon";

interface GroupProps {
  readonly group: ToolGroup<Entry>;
  readonly collapse: Collapse;
  readonly mark: number | null;
  readonly roles: Readonly<Record<string, string>>;
  readonly onToggle: (id: number) => void;
}

/**
 * Rendered again only when one of its entries is a new object or another prop changes, so a call
 * finishing re-renders only its group, and of it only that call's line.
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

function isSameGroup(before: GroupProps, after: GroupProps): boolean {
  const props = ["collapse", "roles", "onToggle"] as const;
  return (
    isSameEntries(before.group.entries, after.group.entries) &&
    findMarkIn(before) === findMarkIn(after) &&
    props.every((prop) => before[prop] === after[prop])
  );
}

function isSameEntries(before: readonly Entry[], after: readonly Entry[]): boolean {
  return before.length === after.length && before.every((entry, index) => entry === after[index]);
}

function findMarkIn(props: GroupProps): number | null {
  return props.mark !== null && props.group.ids.includes(props.mark) ? props.mark : null;
}

interface RowProps {
  readonly entry: Entry;
  readonly call: ToolCall;
  readonly marked: boolean;
  readonly role: string;
}

const CallRow = memo(function CallRow({ entry, call, marked, role }: RowProps) {
  if (call.kind === "request") {
    return <RequestRow entry={entry} call={call} marked={marked} role={role} />;
  }
  return (
    <div role="option" className="tool" data-entry={entry.id} aria-selected={marked} tabIndex={-1}>
      <span className="name">{call.name}</span>{" "}
      <span className="arg">{describeCallArgument(call.name, call.args, call.orbitTool)}</span>{" "}
      <Result result={readCallResult(call)} />
    </div>
  );
});

function RequestRow({ entry, call, marked, role }: RowProps) {
  const line = readRequestLine(entry, call);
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
      {line.form === "shell" ? (
        <>
          <span className="arg">{line.command}</span> <Result result={line.result} />
        </>
      ) : (
        <Reply reply={line.reply} />
      )}
    </div>
  );
}

function Reply({ reply }: { readonly reply: RequestReply }) {
  return (
    <>
      {reply.tone === "running" ? <StatusIcon status="running" /> : null}
      <span className={reply.tone === "err" ? "reply err" : "reply"}>{reply.words}</span>
    </>
  );
}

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
