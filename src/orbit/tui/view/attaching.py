"""Attaching files with ``@path`` in the prompt, without the widgets or the files: the tokens
in the text, which attach a file, the line above the prompt naming them or their refusal, the
text sent without them, the path completed after an ``@``, and the controller that asks the
TUI's machine about the files through :class:`LocalFiles`."""

import posixpath
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from orbit.protocol import Attachment
from orbit.protocol.attachments import (
    AttachmentCheck,
    AttachmentsRefused,
    check_names_and_sizes,
    check_role,
    find_media_type,
    word_size,
)
from orbit.tui.view.explorer import Completion, candidates_line

ATTACHMENT_MARKER = "📎"
"""The marker in front of each file a sent message shows under it."""

# An @ starting a word, then a quoted path or one up to whitespace.
_TOKEN = re.compile(r'(?<!\S)@(?:"([^"]+)"|(\S+))')

# An @ starting the word the cursor ends: an open quote and what follows, or a bare path.
_WORD = re.compile(r'(?<!\S)@(?:"([^"]*)|([^\s"]\S*|))$')

Quoting = Literal["bare", "quoted"]
"""Whether a path after an ``@`` is typed bare or in double quotes."""


@dataclass(frozen=True)
class AtToken:
    """An ``@`` token in the prompt's text: where it ``start``\\ s and ``end``\\ s, and the
    ``path`` it names, as typed."""

    start: int
    end: int
    path: str


@dataclass(frozen=True)
class LocalFile:
    """A file an ``@`` ``token`` attaches: its ``name`` and its ``size`` in bytes."""

    token: AtToken
    name: str
    size: int


@dataclass(frozen=True)
class AtWord:
    """The path typed after the ``@`` the cursor ends: where the ``@`` ``start``\\ s, the
    ``path`` so far and its ``quoting``."""

    start: int
    path: str
    quoting: Quoting


def find_at_tokens(text: str) -> tuple[AtToken, ...]:
    """The ``@`` tokens in ``text``: an ``@`` starting a word, then a path in double quotes or
    one up to whitespace."""
    return tuple(
        AtToken(match.start(), match.end(), match.group(1) or match.group(2))
        for match in _TOKEN.finditer(text)
    )


def pick_attached(
    tokens: Sequence[AtToken], sizes: Mapping[str, int | None]
) -> tuple[LocalFile, ...]:
    """The files the ``tokens`` attach, given ``sizes``, each path's size in bytes, or none
    when it names no file; a token naming no file stays text."""
    return tuple(
        LocalFile(token, posixpath.basename(token.path), size)
        for token in tokens
        if (size := sizes.get(token.path)) is not None
    )


def check_attached(files: Sequence[LocalFile], role: str) -> AttachmentCheck:
    """Whether the ``files`` may be sent to the conversational ``role``: only to the planner,
    by their names and sizes."""
    by_role = check_role(role)
    if isinstance(by_role, AttachmentsRefused):
        return by_role
    return check_names_and_sizes([(file.name, file.size) for file in files])


def word_file(name: str, size: int) -> str:
    """The file ``name`` of ``size`` bytes in words: ``spec.md · 12 KB``."""
    return f"{name} · {word_size(size)}"


def word_attached_line(files: Sequence[LocalFile], role: str) -> str | None:
    """The line above the prompt: each of ``files`` in words, or why they can't be sent to the
    conversational ``role``; none without files."""
    if not files:
        return None
    check = check_attached(files, role)
    if isinstance(check, AttachmentsRefused):
        return check.reason
    return "  ".join(word_file(file.name, file.size) for file in files)


def strip_attached(text: str, files: Sequence[LocalFile]) -> str:
    """``text`` without the tokens of the ``files`` it attaches, each with the spaces before
    it, and without spaces at either end."""
    cuts = sorted((_cut_start(text, file.token.start), file.token.end) for file in files)
    starts = (0, *(end for _, end in cuts))
    ends = (*(start for start, _ in cuts), len(text))
    return "".join(text[start:end] for start, end in zip(starts, ends, strict=True)).strip()


def _cut_start(text: str, start: int) -> int:
    """Where the spaces before ``start`` in ``text`` start."""
    return len(text[:start].rstrip(" \t"))


def word_sent(text: str, files: Sequence[tuple[str, int]]) -> str:
    """What a sent message of ``text`` shows in the conversation: its text, then a line under
    it for each of ``files``, a name and its size in bytes; just those lines without text."""
    lines = [f"{ATTACHMENT_MARKER} {word_file(name, size)}" for name, size in files]
    # Markdown joins lines into a paragraph unless a blank line parts them.
    return "\n\n".join([text, *lines] if text else lines)


def find_at_word(before: str) -> AtWord | None:
    """The path typed after an ``@`` that the text ``before`` the cursor ends with, or none
    when the cursor isn't after one."""
    match = _WORD.search(before)
    if match is None:
        return None
    quoted = match.group(1)
    if quoted is not None:
        return AtWord(match.start(), quoted, "quoted")
    return AtWord(match.start(), match.group(2), "bare")


def find_word_folder(word: AtWord) -> str:
    """The folder, as typed, whose entries complete ``word``'s path: what's before its last
    ``/``, or empty for the working directory."""
    return posixpath.dirname(word.path)


def complete_at_word(word: AtWord, names: Sequence[str]) -> Completion | None:
    """``word`` as a token with its path's last part completed from ``names``, the entries of
    its folder, folders with a trailing ``/``: the one match, or the longest prefix several
    share, with them as candidates; none when nothing matches. Hidden entries match only a
    part starting ``.``."""
    stem = posixpath.basename(word.path)
    matches = tuple(sorted(name for name in names if _is_completion(name, stem)))
    if not matches:
        return None
    head = word.path[: len(word.path) - len(stem)]
    if len(matches) == 1:
        path = head + matches[0]
        return Completion(_word_token(path, word.quoting, "" if path.endswith("/") else '"'))
    path = head + posixpath.commonprefix(matches)
    return Completion(_word_token(path, word.quoting, ""), matches)


def _is_completion(name: str, stem: str) -> bool:
    """Whether the entry ``name`` completes the part ``stem``."""
    return name.startswith(stem) and (stem.startswith(".") or not name.startswith("."))


def _word_token(path: str, quoting: Quoting, close: str) -> str:
    """The token typed for ``path``: bare unless it's ``quoting`` or has a space, and then
    in quotes, ending ``close``, the closing quote once it names a file."""
    if quoting == "bare" and " " not in path:
        return f"@{path}"
    return f'@"{path}{close}'


class FileUnreadable(Exception):
    """A local file couldn't be read; the message says which and why."""


class LocalFiles(Protocol):
    """The files on the TUI's own machine, paths relative to its working directory and ``~``
    expanded."""

    async def find_sizes(self, paths: Sequence[str]) -> dict[str, int | None]:
        """The size in bytes of each of ``paths``, or none for one naming no file."""
        ...

    async def read_encoded(self, path: str) -> str:
        """The content of the file at ``path`` in base64, read and encoded off the event loop;
        raises :class:`FileUnreadable`."""
        ...

    async def list_names(self, folder: str) -> tuple[str, ...]:
        """The names of the entries in ``folder``, folders with a trailing ``/``; none for a
        folder that can't be listed."""
        ...


class AttachedLine(Protocol):
    """The line above the prompt, hidden while it shows nothing."""

    def show(self, note: str | None) -> None:
        """Show ``note``, or hide the line for none."""


@dataclass(frozen=True)
class Unattached:
    """The prompt attaches no file and is sent as typed."""


@dataclass(frozen=True)
class Attaching:
    """The prompt sends ``text`` with the ``attachments`` of the ``files`` its tokens named."""

    text: str
    files: tuple[LocalFile, ...]
    attachments: tuple[Attachment, ...]


@dataclass(frozen=True)
class AttachRefused:
    """The prompt can't be sent with its files, for ``reason``."""

    reason: str


Attached = Unattached | Attaching | AttachRefused
"""What a prompt's ``@`` tokens make of it."""


class PromptFiles:
    """The files the prompt's ``@`` tokens attach, asked of ``files`` and shown on ``line``,
    while ``typed`` says what the prompt holds now."""

    def __init__(self, files: LocalFiles, line: AttachedLine, typed: Callable[[], str]) -> None:
        self._files = files
        self._line = line
        self._typed = typed

    async def show(self, text: str, role: str) -> None:
        """Show what the prompt's ``text`` attaches for the conversational ``role`` on the line,
        unless the prompt has changed while the files were looked at."""
        tokens = find_at_tokens(text)
        if not tokens:
            self._line.show(None)
            return
        files = await self._find_files(tokens)
        if self._typed() == text:
            self._line.show(word_attached_line(files, role))

    async def attach(self, text: str, role: str) -> Attached:
        """What the prompt's ``text`` attaches to send to the conversational ``role``, its files
        read; refused, the reason is shown on the line."""
        tokens = find_at_tokens(text)
        files = await self._find_files(tokens) if tokens else ()
        if not files:
            return Unattached()
        attached = await self._read(text, files, role)
        if isinstance(attached, AttachRefused):
            self._line.show(attached.reason)
        return attached

    async def _find_files(self, tokens: Sequence[AtToken]) -> tuple[LocalFile, ...]:
        """The files the ``tokens`` attach."""
        sizes = await self._files.find_sizes([token.path for token in tokens])
        return pick_attached(tokens, sizes)

    async def _read(self, text: str, files: Sequence[LocalFile], role: str) -> Attached:
        """``text`` with the ``files`` it attaches read, unless they may not go to ``role`` or
        one can't be read."""
        check = check_attached(files, role)
        if isinstance(check, AttachmentsRefused):
            return AttachRefused(check.reason)
        try:
            contents = [await self._files.read_encoded(file.token.path) for file in files]
        except FileUnreadable as exc:
            return AttachRefused(str(exc))
        attachments = tuple(
            _encode(file.name, content) for file, content in zip(files, contents, strict=True)
        )
        return Attaching(strip_attached(text, files), tuple(files), attachments)


def _encode(name: str, content: str) -> Attachment:
    """The attachment of the file ``name`` holding ``content``, already in base64."""
    return Attachment(name=name, media_type=find_media_type(name), content=content)


class CompletingPrompt(Protocol):
    """The prompt whose path after an ``@`` is completed, and the line showing the paths it may
    go on to."""

    @property
    def text(self) -> str:
        """The whole text typed."""
        ...

    def read_before_cursor(self) -> str:
        """The text before the cursor."""
        ...

    def replace_before_cursor(self, start: int, text: str) -> None:
        """Put ``text`` in place of what's between ``start``, an offset into the text before the
        cursor, and the cursor, leaving the cursor after it."""

    def show_candidates(self, candidates: str | None) -> None:
        """Show the ``candidates`` line, or hide it for none."""


class PathCompleter:
    """Completes the path typed after an ``@`` in ``prompt`` from the entries of its folder in
    ``files``, showing the candidates while there are several, until the text changes."""

    def __init__(self, files: LocalFiles, prompt: CompletingPrompt) -> None:
        self._files = files
        self._prompt = prompt
        self._candidates_for: str | None = None  # The text the candidates shown complete.

    def can_complete(self) -> bool:
        """Whether the cursor is after an ``@``, so there's a path to complete."""
        return find_at_word(self._prompt.read_before_cursor()) is not None

    async def complete(self) -> None:
        """Complete the path after the ``@`` the cursor is after, once its folder is listed,
        unless the user typed on meanwhile; nothing when the cursor isn't after one."""
        before = self._prompt.read_before_cursor()
        word = find_at_word(before)
        if word is None:
            return
        names = await self._files.list_names(find_word_folder(word))
        completion = complete_at_word(word, names)
        if completion is not None and self._prompt.read_before_cursor() == before:
            self._put(word, completion)

    def edited(self, text: str) -> None:
        """Hide the candidates shown once the prompt's ``text`` isn't what they complete."""
        if self._candidates_for is not None and text != self._candidates_for:
            self._candidates_for = None
            self._prompt.show_candidates(None)

    def _put(self, word: AtWord, completion: Completion) -> None:
        """Put ``completion`` in place of ``word``, and show its candidates, if it has any."""
        self._prompt.replace_before_cursor(word.start, completion.text)
        if completion.candidates:
            self._candidates_for = self._prompt.text
            self._prompt.show_candidates(candidates_line(completion.candidates))
