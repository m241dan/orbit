import re
from collections.abc import Sequence
from dataclasses import dataclass

from orbit.agent.domain.summary_lines import drop_concerns
from orbit.protocol import TaskSpec, extract_title
from orbit.wording import ELLIPSIS, keep_head

MAX_SUBJECT_CHARACTERS = 72
MAX_PROMPT_CHARACTERS = 2000
_FIXES_HEADING = "Fixed after verification:"
_TRAILER = re.compile(r"[A-Za-z0-9-]+:\s.*|\s+\S.*")


@dataclass(frozen=True)
class Commit:
    id: str
    subject: str


def commit_message(task: TaskSpec, summaries: Sequence[str], fixes: str | None = None) -> str:
    message = f"{_subject(task, summaries)}\n\n{_body(task, fixes)}"
    later = [line for line in map(_extract_summary_title, summaries[1:]) if line]
    if later:
        message += f"\n\n{_FIXES_HEADING}\n" + "\n".join(f"- {line}" for line in later)
    return message


def has_commit_of_any(
    messages: Sequence[str], tasks: Sequence[tuple[TaskSpec, str | None]]
) -> bool:
    """Whether one of ``messages`` is the commit message of the work of one of ``tasks``. A
    message is matched by its body, whatever its subject or appended trailers."""
    bodies = [_clean(_body(task, fixes)) for task, fixes in tasks]
    texts = [_clean(message).partition("\n\n")[2] for message in messages]
    return any(_is_body_of(text, body) for text in texts for body in bodies)


def _is_body_of(text: str, body: str) -> bool:
    head, _, rest = text.partition(f"{body}\n\n")
    return text == body or (not head and _is_after_body(rest)) or _has_trailers_joined(text, body)


def _has_trailers_joined(text: str, body: str) -> bool:
    head, _, rest = text.partition(f"{body}\n")
    return not head and bool(rest) and _is_trailers(body.split("\n\n")[-1]) and _is_trailers(rest)


def _is_after_body(rest: str) -> bool:
    paragraphs = rest.split("\n\n")
    tail = paragraphs[1:] if paragraphs[0].startswith(f"{_FIXES_HEADING}\n") else paragraphs
    return not tail or (len(tail) == 1 and _is_trailers(tail[0]))


def _is_trailers(paragraph: str) -> bool:
    return all(_TRAILER.fullmatch(line) for line in paragraph.splitlines())


def _body(task: TaskSpec, fixes: str | None) -> str:
    if fixes is None:
        return f"Orbit task:\n\n{_quote(task.prompt.strip())}"
    return f"Orbit task:\n\n{_quote(_lead(task.prompt))}\n\nFixes task {fixes}."


def _clean(text: str) -> str:
    lines = [line.rstrip() for line in text.strip().splitlines()]
    kept = [line for i, line in enumerate(lines) if line or (i > 0 and lines[i - 1])]
    return "\n".join(kept).strip()


def _subject(task: TaskSpec, summaries: Sequence[str]) -> str:
    first = _extract_summary_title(summaries[0]) if summaries else ""
    return keep_head(first, MAX_SUBJECT_CHARACTERS, ELLIPSIS) if first else task_title(task)


def _extract_summary_title(summary: str) -> str:
    return extract_title(drop_concerns(summary))


def task_title(task: TaskSpec) -> str:
    return keep_head(extract_title(task.prompt), MAX_SUBJECT_CHARACTERS, ELLIPSIS)


def _quote(prompt: str) -> str:
    return keep_head(prompt, MAX_PROMPT_CHARACTERS, ELLIPSIS)


def _lead(prompt: str) -> str:
    return "\n\n".join(prompt.strip().split("\n\n")[:2])
