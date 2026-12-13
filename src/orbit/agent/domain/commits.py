"""Commit messages for the work agents finish."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from orbit.protocol import TaskSpec, extract_title
from orbit.wording import keep_head

# Git's conventional limit for a subject line, its marker included, and how much of the task to
# quote below it, before its marker.
SUBJECT_LIMIT = 72
PROMPT_LIMIT = 2000
_MARKER = "…"
_FIXES_HEADING = "Fixed after verification:"
_TRAILER = re.compile(r"[A-Za-z0-9-]+:\s.*|\s+\S.*")


@dataclass(frozen=True)
class Commit:
    """A commit: its ``id`` and the ``subject`` of its message, which a rebase keeps."""

    id: str
    subject: str


def commit_message(task: TaskSpec, summaries: Sequence[str], fixes: str | None = None) -> str:
    """The agent's first summary as the subject (or the task's first line without one), the
    task's prompt as the body, and any later summaries, of fixes made after verification
    failed, listed below it. A fix's prompt, for a task that ``fixes`` the task of that id,
    quotes a failed step's output, so only its lead, the step and its command, goes in the
    body, followed by the id of the task it fixes, so fixes of the same step for other tasks
    have bodies of their own."""
    message = f"{_subject(task, summaries)}\n\n{_body(task, fixes)}"
    later = [line for line in map(extract_title, summaries[1:]) if line]
    if later:
        message += f"\n\n{_FIXES_HEADING}\n" + "\n".join(f"- {line}" for line in later)
    return message


def has_commit_of(messages: Sequence[str], task: TaskSpec, fixes: str | None = None) -> bool:
    """Whether one of ``messages``, whole commit messages, is the message ``task``'s work was
    committed with, as :func:`commit_message` makes it, ``fixes`` as there. The subject is the
    agent's summary, which isn't kept, and other tasks' commits can share it, so a message is
    found by its body, which quotes the task, whatever its subject, and whatever trailers a
    hook appended; git's cleanup of trailing spaces and runs of blank lines is undone on both
    sides first."""
    return has_commit_of_any(messages, ((task, fixes),))


def has_commit_of_any(
    messages: Sequence[str], tasks: Sequence[tuple[TaskSpec, str | None]]
) -> bool:
    """Whether one of ``messages``, whole commit messages, is the message the work of one of
    ``tasks``, each paired with the id of the task it fixes, if it's a fix, was committed with,
    as :func:`has_commit_of` finds it."""
    bodies = [_clean(_body(task, fixes)) for task, fixes in tasks]
    texts = [_clean(message).partition("\n\n")[2] for message in messages]
    return any(_is_body_of(text, body) for text in texts for body in bodies)


def _is_body_of(text: str, body: str) -> bool:
    """Whether ``text``, a message's body, is ``body``, alone or followed by its list of fixes,
    a paragraph of trailers a ``commit-msg`` hook appended (such as ``Change-Id: I…``), or
    both, in that order, or with trailers joined onto its last paragraph."""
    head, _, rest = text.partition(f"{body}\n\n")
    return text == body or (not head and _is_after_body(rest)) or _has_trailers_joined(text, body)


def _has_trailers_joined(text: str, body: str) -> bool:
    """Whether ``text`` is ``body`` with trailers joined onto its last paragraph without a
    paragraph break, as ``git interpret-trailers`` appends them when that paragraph is
    itself all trailers."""
    head, _, rest = text.partition(f"{body}\n")
    return not head and bool(rest) and _is_trailers(body.split("\n\n")[-1]) and _is_trailers(rest)


def _is_after_body(rest: str) -> bool:
    """Whether ``rest``, what follows a body's paragraph break, is a list of fixes, a
    paragraph of trailers, or both, in that order."""
    paragraphs = rest.split("\n\n")
    tail = paragraphs[1:] if paragraphs[0].startswith(f"{_FIXES_HEADING}\n") else paragraphs
    return not tail or (len(tail) == 1 and _is_trailers(tail[0]))


def _is_trailers(paragraph: str) -> bool:
    """Whether every line of ``paragraph`` is a git trailer, ``Token: value``, or continues
    one on an indented line."""
    return all(_TRAILER.fullmatch(line) for line in paragraph.splitlines())


def _body(task: TaskSpec, fixes: str | None) -> str:
    """The body of the message ``task``'s work, a fix of task ``fixes`` if given, is committed
    with, before any list of fixes."""
    if fixes is None:
        return f"Orbit task:\n\n{_quote(task.prompt.strip())}"
    return f"Orbit task:\n\n{_quote(_lead(task.prompt))}\n\nFixes task {fixes}."


def _clean(text: str) -> str:
    """``text`` as git's whitespace cleanup leaves a commit message: no trailing spaces on a
    line, runs of blank lines as one, and none at either end."""
    lines = [line.rstrip() for line in text.strip().splitlines()]
    kept = [line for i, line in enumerate(lines) if line or (i > 0 and lines[i - 1])]
    return "\n".join(kept).strip()


def _subject(task: TaskSpec, summaries: Sequence[str]) -> str:
    first = extract_title(summaries[0]) if summaries else ""
    return keep_head(first, SUBJECT_LIMIT, _MARKER) if first else task_title(task)


def task_title(task: TaskSpec) -> str:
    """``task``'s title: its prompt's first line, cut to fit a commit's subject."""
    return keep_head(extract_title(task.prompt), SUBJECT_LIMIT, _MARKER)


def _quote(prompt: str) -> str:
    """``prompt`` whole, or its first :data:`PROMPT_LIMIT` characters and then a marker; the
    marker sits outside the limit, so the quote keeps that many characters of the task."""
    return keep_head(prompt, PROMPT_LIMIT + len(_MARKER), _MARKER)


def _lead(prompt: str) -> str:
    """``prompt``'s first two paragraphs: a fix prompt's title and the command that failed."""
    return "\n\n".join(prompt.strip().split("\n\n")[:2])
