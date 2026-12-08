import { memo, type ReactNode } from "react";
import type { TaskState } from "../protocol";
import type { Entry } from "../state/conversation";
import type { Collapse } from "../view/browsing";
import { findRoleInitial, pickRoleHue } from "../view/roles";
import { findLook, readNotice, readRule, readTaskCard } from "../view/timeline";
import { collapsedLabel } from "../view/transcript";
import { Markdown } from "./Markdown";
import { Icon } from "./NavLists";
import { Spinner } from "./Spinner";
import { StatusIcon } from "./StatusIcon";

/** The caret of a collapsible entry: a chevron, turned down by CSS while the entry's expanded. */
const CARET_PATH = "M9 6l6 6-6 6";

/** The name of the caret button of an entry expanded, which collapses it. */
export const COLLAPSE_LABEL = "Collapse";

/** What each look of entry is drawn with. */
interface Drawn {
  readonly entry: Entry;
  readonly marked: boolean;
  readonly heading: string | null;
  readonly role: string;
  readonly task: TaskState | null;
  readonly collapse: Collapse | null;
  readonly onToggle: () => void;
}

/**
 * `entry` in the reading column, drawn as its look says: your prompt as a bubble, a message under
 * the heading `heading`, with the avatar of its speaker's `role`, if it has one, and dim while its
 * agent thinks out loud, a task's header as a card showing where `task` stands, orbit's notes as
 * notices, a rule across the column, and a call as its one line. It carries the accent bar while
 * it's `marked`, and is `collapse`d to its first line, or expanded, if it can be, a click on its
 * caret going to `onToggle`. It renders again only when `entry` is a new object or another prop
 * changes, so a live event re-renders only the entries it changed.
 */
export const EntryView = memo(function EntryView({
  entry,
  heading,
  role,
  task = null,
  marked = false,
  collapse = null,
  onToggle,
}: {
  readonly entry: Entry;
  readonly heading: string | null;
  readonly role: string;
  readonly task?: TaskState | null;
  readonly marked?: boolean;
  readonly collapse?: Collapse | null;
  readonly onToggle: (id: number) => void;
}) {
  const toggled = () => onToggle(entry.id);
  const drawn = { entry, marked, heading, role, task, collapse, onToggle: toggled };
  switch (findLook(entry)) {
    case "prompt":
      return <Bubble drawn={drawn} />;
    case "message":
      return <Message drawn={drawn} />;
    case "task":
      return <Card drawn={drawn} />;
    case "notice":
      return <NoticeLine drawn={drawn} />;
    case "rule":
      return <Rule drawn={drawn} />;
    case "line":
      return <Line drawn={drawn} />;
  }
});

/** Your prompt, as markdown in a bubble on the right. */
function Bubble({ drawn }: { readonly drawn: Drawn }) {
  return (
    <Item drawn={drawn} className="user-msg">
      <div className="bubble">
        <Collapsible text={drawn.entry.text} drawn={drawn}>
          <Markdown text={drawn.entry.text} />
        </Collapsible>
      </div>
    </Item>
  );
}

/** A message, as markdown, under its heading and beside its speaker's avatar if it has one. */
function Message({ drawn }: { readonly drawn: Drawn }) {
  const { entry, heading, role } = drawn;
  return (
    <Item drawn={drawn} className={entry.turn === null ? "entry" : "entry dim"}>
      {heading === null ? <span className="avatar-gap" /> : <Avatar role={role} />}
      <div className="entry-body">
        {heading === null ? null : <div className="entry-name">{heading}</div>}
        <Collapsible text={entry.text} drawn={drawn}>
          <Markdown text={entry.text} />
        </Collapsible>
      </div>
    </Item>
  );
}

/**
 * The avatar of `role`: its initial, drawn by CSS from `data-initial` so it isn't read as part
 * of the entry's words, on its hue.
 */
function Avatar({ role }: { readonly role: string }) {
  return (
    <span
      className="avatar"
      data-initial={findRoleInitial(role)}
      style={{ background: `var(--role-${pickRoleHue(role)})` }}
      aria-hidden="true"
    />
  );
}

/** A task's header, as a card: where its task stands, its id, its title and its role. */
function Card({ drawn }: { readonly drawn: Drawn }) {
  const { entry, task } = drawn;
  const card = readTaskCard(entry, task);
  return (
    <Item drawn={drawn} className="task-card">
      {card.status === null ? null : <StatusIcon status={card.status} />}
      <span className="id">{card.id}</span>
      <div className="title">
        <Collapsible text={card.title} drawn={drawn}>
          {card.title}
        </Collapsible>
      </div>
      {card.role === null ? null : <span className="role-tag">{card.role}</span>}
    </Item>
  );
}

/** One of orbit's notes, as a notice: its status icon, if any, and its words, in its tone. */
function NoticeLine({ drawn }: { readonly drawn: Drawn }) {
  const notice = readNotice(drawn.entry.kind, drawn.entry.text);
  return (
    <Item drawn={drawn} className={notice.tone === "plain" ? "notice" : `notice ${notice.tone}`}>
      {notice.icon === null ? null : <StatusIcon status={notice.icon} />}
      <Collapsible text={notice.words} drawn={drawn}>
        <span className="words">{notice.words}</span>
      </Collapsible>
    </Item>
  );
}

/** A rule across the column: its words, and its tokens apart, in monospace. */
function Rule({ drawn }: { readonly drawn: Drawn }) {
  const { entry } = drawn;
  const rule = readRule(entry.text);
  return (
    <Item drawn={drawn} className={entry.kind === "error_rule" ? "rule error" : "rule"}>
      <span>{rule.words}</span>
      {rule.tokens === null ? null : <span className="mono">{rule.tokens}</span>}
    </Item>
  );
}

/** A call's one line, or a tool's output, collapsible if it can be. */
function Line({ drawn }: { readonly drawn: Drawn }) {
  const { entry } = drawn;
  return (
    <Item drawn={drawn} className={`call call-${entry.kind}`}>
      <Collapsible text={entry.text} drawn={drawn}>
        <Plain text={entry.text} spinner={entry.spinner} />
      </Collapsible>
    </Item>
  );
}

/**
 * `children`, drawing `text` in full: as they are if `drawn`'s entry can't collapse; else behind
 * a caret, turned down, while expanded, or only `text`'s first line and how many lines follow,
 * behind a caret, while collapsed; a click on the caret going to `drawn`'s `onToggle`.
 */
function Collapsible({
  text,
  drawn,
  children,
}: {
  readonly text: string;
  readonly drawn: Drawn;
  readonly children: ReactNode;
}) {
  const { collapse, onToggle } = drawn;
  if (collapse === null) {
    return children;
  }
  if (collapse === "collapsed") {
    return (
      <button type="button" className="caret-toggle" aria-expanded={false} onClick={onToggle}>
        <Icon path={CARET_PATH} />
        {collapsedLabel(text)}
      </button>
    );
  }
  return (
    <div className="expanded">
      <button
        type="button"
        className="caret-toggle"
        aria-expanded={true}
        aria-label={COLLAPSE_LABEL}
        onClick={onToggle}
      >
        <Icon path={CARET_PATH} />
      </button>
      {children}
    </div>
  );
}

/** Plain `text`, the spinner turning at its place `spinner` in it while its call runs. */
function Plain({ text, spinner }: { readonly text: string; readonly spinner: number | null }) {
  if (spinner === null) {
    return <div className="plain">{text}</div>;
  }
  return (
    <div className="plain">
      {text.slice(0, spinner)}
      <Spinner />
      {text.slice(spinner)}
    </div>
  );
}

/** The item of `drawn`'s entry, of `className`, holding `children`, current while it's marked. */
function Item({
  drawn,
  className,
  children,
}: {
  readonly drawn: Drawn;
  readonly className: string;
  readonly children: ReactNode;
}) {
  return (
    <li
      className={className}
      data-entry={drawn.entry.id}
      aria-current={drawn.marked ? "true" : undefined}
    >
      {children}
    </li>
  );
}
