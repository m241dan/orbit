"""Redaction and cutting for telemetry text: secrets replaced by ``[redacted:<kind>]``, long
text cut to its head and tail around a marker naming how much was cut, and a log record too large
to send replaced by a small one.

Standard library only, like the rest of ``orbit.tracing``.
"""

import json
import re
from bisect import bisect_left
from collections.abc import Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, fields, is_dataclass, replace
from functools import lru_cache, reduce
from itertools import chain, count
from typing import TYPE_CHECKING

from orbit.tracing.names import AttributeKey, RecordName
from orbit.tracing.port import Attributes, AttributeValue

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

LARGEST_RECORD = 1024 * 1024
"""The most bytes a log record's body and attributes may take serialized; a larger record is
replaced by an ``orbit.log.oversize`` one."""

_EDGE_TRIES = 8
"""The most edges tried for each slice, each further in when the last left the slice redacted
under half the limit."""

LONGEST_ID = 256
"""The most bytes, in UTF-8, a string attribute may take to be kept on an oversize record."""

# Known secrets shorter than this are left in the text, so a short header value can't blank
# common words.
_SHORTEST_SECRET = 8

# Prefix- and structure-anchored patterns only: shape or entropy rules would blank the SHAs and
# UUIDs an analyser needs. ``sk-ant-`` comes before ``sk-`` so an Anthropic key is named as one.
# Each prefix must start a token, so ``risk-assessment-…`` or ``task-management-…`` stays. In
# escaped text, such as JSON, a repr or a URL query, a token also starts after a backslash escape
# (``\n``, ``\"``) or a percent-escape (``%3D``), whose last character is a letter or digit.
_TOKEN_START = r"(?:(?<![A-Za-z0-9_-])|(?<=\\[nrt\"'])|(?<=%[0-9A-Fa-f]{2}))"
# What ends a URL's userinfo: the ``/``, whitespace, ``?`` or ``#`` that ends its authority, and
# the quotes, brackets and backslash RFC 3986 doesn't allow unencoded there, which close a URL in
# JSON, markup or prose, so ``"https://u:p@h","email":"me@x.org"`` keeps its host and field.
_USERINFO_END = r"/\s?#\"'<>()\[\]{}\\"
# One character of a userinfo, or a whole marker an earlier redaction left in it, such as the
# user's ``[redacted:github-token]``, so the whole userinfo is still replaced.
_USERINFO_MARKER = r"\[redacted:[A-Za-z0-9_.-]+\]"
_USERINFO_CHAR = rf"(?:{_USERINFO_MARKER}|[^{_USERINFO_END}])"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(_TOKEN_START + r"sk-ant-[A-Za-z0-9_-]+"), "anthropic-key"),
    (re.compile(_TOKEN_START + r"sk-[A-Za-z0-9_-]{20,}"), "openai-key"),
    (re.compile(_TOKEN_START + r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]+"), "github-token"),
    (re.compile(_TOKEN_START + r"AKIA[0-9A-Z]{16}"), "aws-access-key"),
    (re.compile(_TOKEN_START + r"xox[bp]-[A-Za-z0-9-]+"), "slack-token"),
    # Anchored on URL structure, ``scheme://user:password@``, the whole userinfo replaced, as the
    # user can be a token too; last, so a token in it is named by its own kind first. RFC 3986
    # lets userinfo hold ``,`` and ``;`` unencoded, and git takes an unencoded ``@`` in the
    # password, so the password runs to the last ``@`` before whatever ends the userinfo.
    (
        re.compile(
            rf"(?<=://)(?:{_USERINFO_MARKER}|[^@:{_USERINFO_END}])*:"
            rf"(?:{_USERINFO_MARKER}|[^@{_USERINFO_END}]){_USERINFO_CHAR}*(?=@)"
        ),
        "url-credential",
    ),
)

_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
# A key's body without its END line, as tool output cut short or ``head id_rsa`` leaves it: the
# base64 and header lines after BEGIN, up to a blank line or anything else. A line break may be
# escaped (a literal ``\n`` or ``\r\n``), as in a JSON ``private_key`` field.
_KEY_BODY = re.compile(r"(?:[ \t]*(?:\r?\n|(?:\\r)?\\n)[A-Za-z0-9+/=:, \t-]+)*")

# Every private key starts with a BEGIN line, and only a key spans more than a known secret or
# a token, so text with no BEGIN line before a slice edge has no key across it.
_KEY_START = "-----BEGIN"

_EDGE_MARGIN = 4096
"""The characters each slice of a long string keeps past half the limit, so the slice redacted
still holds half the limit when redaction shortens it."""

_EDGE_SEARCH = 4096
"""The most characters searched for a slice edge, and for the start of the whitespace before
one."""

# A slice edge is just before one of these. No pattern or bearer token holds whitespace, a comma
# or a semicolon, but for a URL credential's userinfo, which may hold a comma or semicolon but no
# whitespace, so one inside a userinfo is no edge. A bearer header holds only whitespace, never a
# comma or semicolon. The URL credential's ``://`` and ``@`` sit right beside it, so neither can
# fall across an edge either.
_EDGE_CANDIDATE = ",;"
# The ``://`` before a userinfo with nothing after it that ends one, and the userinfo's rest up
# to its ``@``.
_USERINFO_BEFORE = re.compile(rf"://{_USERINFO_CHAR}*\Z")
_USERINFO_AFTER = re.compile(rf"{_USERINFO_CHAR}*@")
# A search window holding userinfo characters only, so the ``://`` or ``@`` may lie beyond it, as
# the URL credential pattern has no length limit; a marker may be cut at the window's start or end.
_USERINFO_RUN_BEFORE = re.compile(rf"(?:[A-Za-z0-9_.:-]*\])?{_USERINFO_CHAR}*")
_USERINFO_RUN_AFTER = re.compile(rf"{_USERINFO_CHAR}*(?:\[[A-Za-z0-9_.:-]*)?")
# What a bearer header's whitespace can follow: ``authorization`` or a quote or backslash after
# it, ``:`` or ``=``, or ``bearer``.
_BEARER_ANCHOR_ENDS = frozenset("nNrR\"'\\:=")

# Quotes may be escaped with a backslash, as in JSON inside a JSON string; the token ends before
# a backslash, so the escaped quote after it stays.
_BEARER = re.compile(r"(?i:(authorization\\?[\"']?\s*[:=]\s*\\?[\"']?bearer\s+))[^\s\"',;\\]+")
# The value of a structured ``Authorization`` header, a mapping's value or a header pair's second
# item, has no ``authorization`` of its own for ``_BEARER`` to anchor on: its credential is the
# first token, after leading whitespace and any one scheme word, which is kept as written.
_HEADER_CREDENTIAL = re.compile(r"^(\s*([A-Za-z][A-Za-z0-9._-]*\s+)?)[^\s\"',;]+")
_AUTHORIZATION_HEADERS = frozenset({"authorization", "proxy-authorization"})


def redact_text(text: str, secrets: Mapping[str, str]) -> str:
    """``text`` with every known secret in ``secrets`` (each mapped to its kind) and every match
    of a known secret pattern replaced by ``[redacted:<kind>]``."""
    known = _redact_known(text, secrets)
    keyless = _redact_private_keys(known)
    patterned = _redact_patterns(keyless)
    return _BEARER.sub(lambda match: f"{match.group(1)}[redacted:bearer-token]", patterned)


@dataclass(frozen=True)
class _KnownSecrets:
    """The known secrets at least ``_SHORTEST_SECRET`` long, ``usable``, longest first, and the
    ``pattern`` matching any of them, preferring the longest, or ``None`` with none."""

    usable: tuple[str, ...]
    pattern: re.Pattern[str] | None


@lru_cache(maxsize=16)
def _compile_known(secrets: frozenset[str]) -> _KnownSecrets:
    """The known secrets of ``secrets`` compiled once, rather than for every string redacted."""
    usable = tuple(
        sorted(
            (secret for secret in secrets if len(secret) >= _SHORTEST_SECRET),
            key=len,
            reverse=True,
        )
    )
    pattern = re.compile("|".join(re.escape(secret) for secret in usable)) if usable else None
    return _KnownSecrets(usable, pattern)


def _redact_known(text: str, secrets: Mapping[str, str]) -> str:
    """``text`` with each secret in ``secrets`` at least ``_SHORTEST_SECRET`` long replaced by
    ``[redacted:<kind>]``, longest first so one secret inside another doesn't leave a part."""
    pattern = _compile_known(frozenset(secrets)).pattern
    if pattern is None:
        return text
    return pattern.sub(lambda match: f"[redacted:{secrets[match.group(0)]}]", text)


def _redact_private_keys(text: str) -> str:
    """``text`` with each private key, from its BEGIN line to the next END line or, with none,
    to the end of its body, replaced by ``[redacted:private-key]``."""
    bounds = [0, *chain.from_iterable(_find_private_keys(text)), len(text)]
    kept = (text[start:stop] for start, stop in zip(bounds[::2], bounds[1::2], strict=True))
    return "[redacted:private-key]".join(kept)


def _find_private_keys(text: str) -> Iterator[tuple[int, int]]:
    """The start and end of each private key in ``text``, in order and without overlaps."""
    # END lines are found once, so a BEGIN without one doesn't rescan the rest of the text.
    ends = [(match.start(), match.end()) for match in _KEY_END.finditer(text)]
    position = 0
    while (begin := _KEY_BEGIN.search(text, position)) is not None:
        position = _find_private_key_end(text, begin.end(), ends)
        yield begin.start(), position


def _find_private_key_end(text: str, body_start: int, ends: list[tuple[int, int]]) -> int:
    """The end of the private key whose body starts at ``body_start`` in ``text``: the end of
    the first of ``ends`` after it, or with none, the end of its base64 lines."""
    index = bisect_left(ends, (body_start, 0))
    if index < len(ends):
        return ends[index][1]
    body = _KEY_BODY.match(text, body_start)
    assert body is not None, "_KEY_BODY matches the empty string"
    return body.end()


def _redact_patterns(text: str) -> str:
    """``text`` with every match of ``_PATTERNS`` replaced by ``[redacted:<kind>]``, in order."""
    return reduce(
        lambda redacted, entry: entry[0].sub(f"[redacted:{entry[1]}]", redacted), _PATTERNS, text
    )


def cut_text(text: str, limit_bytes: int, setting: str) -> str:
    """``text`` whole if it's no longer than ``limit_bytes`` in UTF-8 or the limit is 0, else its
    first and last half of the limit around a marker naming how much was cut and by ``setting``.
    """
    encoded = text.encode()
    if limit_bytes == 0 or len(encoded) <= limit_bytes:
        return text
    half = limit_bytes // 2
    return _join_cut(
        encoded[:half], len(encoded) - 2 * half, encoded[len(encoded) - half :], setting
    )


def _join_cut(head: bytes, cut_bytes: int, tail: bytes, setting: str) -> str:
    """``head`` and ``tail`` around a marker naming the ``cut_bytes`` cut by ``setting``."""
    # A character split at either end is dropped rather than garbled.
    return (
        f"{head.decode(errors='ignore')}\n… {_format_size(cut_bytes)} cut by orbit's {setting} …"
        f"\n{tail.decode(errors='ignore')}"
    )


type _Slice = tuple[int, bytes]
"""Where a slice of a long string ends or starts, and the slice redacted, in UTF-8."""


@dataclass(frozen=True)
class _Slicing:
    """A long ``text`` to cut to a head and a tail slice that each redact, with ``secrets`` and
    the ``usable`` ones of them, to at least ``half`` bytes."""

    text: str
    half: int
    secrets: Mapping[str, str]
    usable: tuple[str, ...]


def _cut_slices(
    text: str, limit_bytes: int, secrets: Mapping[str, str], setting: str
) -> str | None:
    """``text`` redacted and cut as ``cut_text(redact_text(text, secrets), ...)`` would cut it,
    but for the marker counting the middle unredacted, redacting only the slices
    :func:`_find_slices` says; ``None`` when there are none."""
    slices = None if limit_bytes == 0 else _find_slices(text, limit_bytes // 2, secrets)
    if slices is None:
        return None
    (head_end, head), (tail_start, tail) = slices
    half = limit_bytes // 2
    middle = text[head_end:tail_start]
    # An ASCII string knows it is; another is encoded only to be counted.
    middle_bytes = len(middle) if middle.isascii() else len(middle.encode())
    cut_bytes = len(head) + middle_bytes + len(tail) - 2 * half
    return _join_cut(head[:half], cut_bytes, tail[len(tail) - half :], setting)


def _find_slices(text: str, half: int, secrets: Mapping[str, str]) -> tuple[_Slice, _Slice] | None:
    """The head and the tail slice of ``text`` as :func:`_find_head` and :func:`_find_tail`
    say, from ``half`` and ``_EDGE_MARGIN`` characters in from either end; ``None`` when
    ``text`` is too short for both, when either has no edge or the two meet, or when ``text``
    may hold a private key before its tail, which redaction could carry across the edge."""
    reach = half + _EDGE_MARGIN
    if len(text) < 2 * (reach + _EDGE_SEARCH) or _can_hold_key(text, len(text) - reach, secrets):
        return None
    slicing = _Slicing(text, half, secrets, _compile_known(frozenset(secrets)).usable)
    head = _find_head(slicing, reach, _EDGE_TRIES)
    tail = _find_tail(slicing, len(text) - reach, _EDGE_TRIES)
    if head is None or tail is None or head[0] >= tail[0]:
        return None
    return head, tail


def _find_head(slicing: _Slicing, start: int, tries: int) -> _Slice | None:
    """The head slice of ``slicing``'s text up to its first edge at or after ``start``, as
    :func:`_is_edge` says, searched for over ``_EDGE_SEARCH`` characters; while it redacts to
    under half the limit, the one past the shortfall instead, at most ``tries`` times in all."""
    text = slicing.text
    end = _find_edge(text, range(start, min(start + _EDGE_SEARCH, len(text))), slicing.usable)
    if end is None:
        return None
    head = redact_text(text[:end], slicing.secrets).encode()
    if len(head) >= slicing.half:
        return end, head
    return None if tries == 1 else _find_head(slicing, end + slicing.half - len(head), tries - 1)


def _find_tail(slicing: _Slicing, start: int, tries: int) -> _Slice | None:
    """The tail slice of ``slicing``'s text from its last edge at or before ``start``, as
    :func:`_find_head` finds the head's."""
    text = slicing.text
    begin = _find_edge(text, range(start, max(start - _EDGE_SEARCH, 0), -1), slicing.usable)
    if begin is None:
        return None
    tail = redact_text(text[begin:], slicing.secrets).encode()
    if len(tail) >= slicing.half:
        return begin, tail
    return None if tries == 1 else _find_tail(slicing, begin - slicing.half + len(tail), tries - 1)


def _can_hold_key(text: str, stop: int, secrets: Mapping[str, str]) -> bool:
    """Whether ``text`` before ``stop``, or a kind in ``secrets`` its redaction writes, holds a
    private key's BEGIN line."""
    return text.find(_KEY_START, 0, stop) != -1 or any(
        _KEY_START in kind for kind in secrets.values()
    )


def _find_edge(text: str, positions: range, usable: Sequence[str]) -> int | None:
    """The first of ``positions`` that is an edge of ``text`` as :func:`_is_edge` says."""
    return next((position for position in positions if _is_edge(text, position, usable)), None)


def _is_edge(text: str, position: int, usable: Sequence[str]) -> bool:
    """Whether ``text`` can be cut just before ``position`` with no secret across the cut: the
    character there is whitespace not inside a bearer header, or a comma or a semicolon not
    inside a URL's userinfo, and no occurrence of a known secret in ``usable`` holds it or the
    one before it."""
    character = text[position]
    is_candidate = (character in _EDGE_CANDIDATE and not _is_inside_userinfo(text, position)) or (
        character.isspace() and _is_outside_bearer_header(text, position)
    )
    return is_candidate and not any(
        text.find(secret, max(position - len(secret), 0), position + len(secret)) != -1
        for secret in usable
    )


def _is_outside_bearer_header(text: str, position: int) -> bool:
    """Whether the whitespace at ``position`` in ``text`` follows, within ``_EDGE_SEARCH``
    characters, something a bearer header's whitespace can't."""
    before = text[max(position - _EDGE_SEARCH, 0) : position].rstrip()
    return before != "" and before[-1] not in _BEARER_ANCHOR_ENDS


def _is_inside_userinfo(text: str, position: int) -> bool:
    """Whether the character at ``position`` in ``text`` may be in a URL's userinfo: whether it
    follows a ``://`` and comes before an ``@``, with nothing between them that ends a URL's
    userinfo, each within ``_EDGE_SEARCH`` characters or beyond a window of that many that holds
    nothing ending one, as the userinfo may be longer than the window."""
    return _can_follow_scheme(text, position) and _can_precede_at(text, position)


def _can_follow_scheme(text: str, position: int) -> bool:
    """Whether the userinfo characters before ``position`` in ``text`` run back to a ``://``
    or through the whole ``_EDGE_SEARCH`` characters before it, with text before those."""
    # Two characters more, so a ``://`` cut by the window's start is still found.
    before = text[max(position - _EDGE_SEARCH - 2, 0) : position]
    return _USERINFO_BEFORE.search(before) is not None or (
        position > _EDGE_SEARCH
        and _USERINFO_RUN_BEFORE.fullmatch(text, position - _EDGE_SEARCH, position) is not None
    )


def _can_precede_at(text: str, position: int) -> bool:
    """Whether the userinfo characters from ``position`` in ``text`` run to an ``@`` or through
    the whole ``_EDGE_SEARCH`` characters from it, with text after those."""
    end = position + _EDGE_SEARCH
    return _USERINFO_AFTER.match(text, position, end) is not None or (
        end < len(text) and _USERINFO_RUN_AFTER.fullmatch(text, position, end) is not None
    )


def _format_size(count: int) -> str:
    """``count`` bytes, readably."""
    if count < 1024:
        return f"{count} bytes"
    if count < 1024 * 1024:
        return f"{round(count / 1024)} KB"
    return f"{round(count / (1024 * 1024))} MB"


def prepare_body(
    value: object, limit_bytes: int, secrets: Mapping[str, str], setting: str
) -> object:
    """``value``, a JSON-able value, with every string in it, however deeply nested in mappings
    and sequences, redacted as :func:`redact_text` says and then cut as :func:`cut_text` says; a
    mapping as a dict, a tuple as a tuple and another sequence as a list; numbers, bools and
    ``None`` as they are. A dict key that JSON allows (a string, number, bool or ``None``) stays
    as it is, and any other key, like ``bytes`` and ``bytearray`` values, becomes the marker
    :func:`_mark_unserialisable` says, numbered as :func:`_prepare_keys` says when that marker
    is already a key, so no value is lost. Under an authorization header, a mapping key or the
    first of a two-item sequence that is ``authorization`` or ``proxy-authorization``, any case,
    as a string or ``bytes``, the credential of a string or ``bytes`` value, or of each such item
    of a list or tuple value, is redacted too, as :func:`_redact_header` says: ``Bearer …`` to
    ``Bearer [redacted:bearer-token]``, ``Basic …`` or another scheme to
    ``Basic [redacted:authorization-credential]``, and a bare credential whole. A set or
    frozenset becomes a list of its items prepared, as :func:`_prepare_set` says, and a dataclass
    instance a mapping of its fields prepared, as :func:`_prepare_dataclass` says, leaving out
    ``repr=False`` fields, so bytes they hold become the marker. A value met again inside itself,
    such as a dict holding itself, becomes the marker :func:`_mark_cycle` says. Any other object
    becomes its ``str``, and is redacted and cut like any string, so no secret passes unseen. A
    string far longer than the limit has only a head and a tail slice redacted, as
    :func:`_cut_slices` says, so the cost stays in proportion to the limit."""
    return _prepare(value, _Preparing(limit_bytes, secrets, setting))


@dataclass(frozen=True)
class _Preparing:
    """How a body is being prepared: cut to ``limit_bytes`` with markers naming ``setting``,
    redacting ``secrets``, inside the values whose ids are in ``open_ids``, each still being
    prepared further up."""

    limit_bytes: int
    secrets: Mapping[str, str]
    setting: str
    open_ids: frozenset[int] = frozenset()


def _prepare(value: object, preparing: _Preparing) -> object:
    """``value`` prepared as :func:`prepare_body` says, under ``preparing``: the marker
    :func:`_mark_cycle` says when ``value`` is one of the values being prepared further up."""
    # Ids stay unique here: every value in ``open_ids`` is held by a caller further up the stack.
    if isinstance(value, str):
        return _prepare_text(value, preparing)
    if id(value) in preparing.open_ids:
        return _mark_cycle(value)
    inner = replace(preparing, open_ids=preparing.open_ids | {id(value)})
    if isinstance(value, Mapping):
        return _prepare_mapping(value, inner)
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        return _prepare_sequence(value, inner)
    return _prepare_other(value, inner)


def _prepare_mapping(value: Mapping[object, object], preparing: _Preparing) -> dict[object, object]:
    """``value`` as a dict, its keys prepared as :func:`_prepare_keys` says and each value as
    :func:`_prepare_header` says under its key."""
    return {
        prepared_key: _prepare_header(key, item, preparing)
        for (key, item), prepared_key in zip(
            value.items(), _prepare_keys(tuple(value)), strict=True
        )
    }


def _prepare_text(text: str, preparing: _Preparing) -> str:
    """``text`` redacted and cut, by its slices as :func:`_cut_slices` says when it can, else
    whole."""
    limit_bytes, secrets, setting = preparing.limit_bytes, preparing.secrets, preparing.setting
    sliced = _cut_slices(text, limit_bytes, secrets, setting)
    return (
        sliced if sliced is not None else cut_text(redact_text(text, secrets), limit_bytes, setting)
    )


def _mark_cycle(value: object) -> str:
    """The marker sent in place of ``value``, met again inside itself, naming its type: never
    its repr, which would hold the cycle."""
    return f"[cycle: {type(value).__name__}]"


def _mark_unserialisable(value: object) -> str:
    """The marker sent in place of ``value``, which JSON can't hold, naming its type: never its
    repr, which redaction may not see a secret through, as with escaped bytes."""
    return f"[unserialisable: {type(value).__name__}]"


def _prepare_keys(keys: Sequence[object]) -> tuple[object, ...]:
    """``keys``, in order, each as it is if JSON allows it as a dict key, else its marker as
    :func:`_mark_unserialisable` says, numbered as :func:`_number_marker` says when the plain
    marker is a key already taken, so every key gives a distinct one."""
    # A marker rather than ``skipkeys``, so the record still shows the field was there; the
    # JSON-able keys are taken first, so a string key equal to a marker stays as it is.
    kept = frozenset(key for key in keys if _is_json_key(key))
    start: tuple[tuple[object, ...], frozenset[object]] = ((), kept)
    prepared, _ = reduce(_add_key, keys, start)
    return prepared


def _add_key(
    state: tuple[tuple[object, ...], frozenset[object]], key: object
) -> tuple[tuple[object, ...], frozenset[object]]:
    """``state``, the keys prepared so far and the keys taken, with ``key`` prepared as
    :func:`_prepare_keys` says and added to both."""
    prepared, taken = state
    if _is_json_key(key):
        return (*prepared, key), taken
    marker = next(
        numbered for number in count(1) if (numbered := _number_marker(key, number)) not in taken
    )
    return (*prepared, marker), taken | {marker}


def _is_json_key(key: object) -> bool:
    """Whether JSON allows ``key`` as a dict key: a string, number, bool or ``None``."""
    return isinstance(key, str | int | float | None)


def _number_marker(key: object, number: int) -> str:
    """The marker for ``key`` as :func:`_mark_unserialisable` says, plain for ``number`` 1 and
    with ``#<number>`` after its type for any other: ``[unserialisable: tuple #2]``."""
    return (
        _mark_unserialisable(key)
        if number == 1
        else f"[unserialisable: {type(key).__name__} #{number}]"
    )


def _prepare_other(value: object, preparing: _Preparing) -> object:
    """``value`` as it is for a number, a bool or ``None``, its marker as
    :func:`_mark_unserialisable` says for ``bytes`` and ``bytearray``, a list for a set as
    :func:`_prepare_set` says, a mapping for a dataclass instance as :func:`_prepare_dataclass`
    says, else, a dataclass class included, its ``str`` prepared as :func:`prepare_body` says;
    under ``preparing``, which holds ``value``'s id."""
    if isinstance(value, int | float | None):
        return value
    if isinstance(value, bytes | bytearray):
        return _mark_unserialisable(value)
    if isinstance(value, Set):
        return _prepare_set(value, preparing)
    if is_dataclass(value) and not isinstance(value, type):
        return _prepare_dataclass(value, preparing)
    return _prepare(str(value), preparing)


def _prepare_set(value: Set[object], preparing: _Preparing) -> list[object]:
    """The items of ``value``, each prepared as :func:`prepare_body` says, as a list sorted by
    their JSON text, so the same set always gives the same list."""
    # Item by item rather than the set's ``str``, whose repr of bytes escapes a secret past
    # redaction.
    return sorted(
        (_prepare(item, preparing) for item in value),
        key=lambda prepared: json.dumps(prepared, default=repr),
    )


def _prepare_dataclass(value: DataclassInstance, preparing: _Preparing) -> object:
    """``value``, a dataclass instance, as a mapping of its ``repr=True`` fields' names to their
    values, prepared as :func:`prepare_body` says for a mapping; a field it would itself be met
    in again becomes the marker :func:`_mark_cycle` says."""
    # ``fields`` rather than ``asdict``, which deep-copies every value first; ``repr=False``
    # fields left out as the generated repr leaves them, the usual way to hide a credential.
    return _prepare(
        {field.name: getattr(value, field.name) for field in fields(value) if field.repr},
        preparing,
    )


def _prepare_header(name: object, value: object, preparing: _Preparing) -> object:
    """``value`` prepared as :func:`prepare_body` says, with its credential redacted first as
    :func:`_redact_header` says when ``name`` is an authorization header as
    :func:`_is_authorization` says: a string or ``bytes`` value, or each string or ``bytes`` item
    of a list or tuple value."""
    if not _is_authorization(name):
        return _prepare(value, preparing)
    redacted = (
        tuple(_redact_header(item) for item in value)
        if isinstance(value, tuple)
        else [_redact_header(item) for item in value]
        if isinstance(value, list)
        else _redact_header(value)
    )
    return _prepare(redacted, preparing)


def _is_authorization(name: object) -> bool:
    """Whether ``name``, a string or UTF-8 ``bytes``, is ``authorization`` or
    ``proxy-authorization``, any case."""
    text = name.decode(errors="replace") if isinstance(name, bytes | bytearray) else name
    return isinstance(text, str) and text.lower() in _AUTHORIZATION_HEADERS


def _redact_header(value: object) -> object:
    """``value``, a string or ``bytes`` decoded, with its credential redacted: the first token
    after leading whitespace and any one scheme word, which stays, as ``[redacted:bearer-token]``
    after ``Bearer``, any case, else as ``[redacted:authorization-credential]``; any other value
    as it is."""
    text = value.decode(errors="replace") if isinstance(value, bytes | bytearray) else value
    if not isinstance(text, str):
        return value
    return _HEADER_CREDENTIAL.sub(_replace_credential, text)


def _replace_credential(match: re.Match[str]) -> str:
    """The scheme and whitespace ``match`` found, then the placeholder for its credential."""
    scheme = (match.group(2) or "").strip().lower()
    kind = "bearer-token" if scheme == "bearer" else "authorization-credential"
    return f"{match.group(1)}[redacted:{kind}]"


def _prepare_sequence(
    value: Sequence[object], preparing: _Preparing
) -> tuple[object, ...] | list[object]:
    """``value`` with each item prepared as :func:`prepare_body` says, the second of a pair as
    a header named by the first: a tuple for a tuple, else a list."""
    items = (
        (_prepare(value[0], preparing), _prepare_header(value[0], value[1], preparing))
        if len(value) == 2
        else (_prepare(item, preparing) for item in value)
    )
    return tuple(items) if isinstance(value, tuple) else list(items)


@dataclass(frozen=True)
class PreparedRecord:
    """A log record as it's sent: its event ``name``, its ``body`` as JSON text and its
    ``attributes``."""

    name: str
    body: str
    attributes: Attributes


def prepare_record(
    name: str,
    body: object,
    attributes: Attributes,
    limit_bytes: int,
    secrets: Mapping[str, str],
) -> PreparedRecord:
    """The record called ``name`` with ``body`` prepared as :func:`prepare_body` says, under
    ``log_field_kb``'s ``limit_bytes`` and with ``secrets``, as JSON text, and ``attributes``;
    if the body's text and the attributes take over :data:`LARGEST_RECORD` bytes serialized, a
    :data:`RecordName.OVERSIZE` record in its place, with an empty body, the id attributes as
    :func:`_is_id` says, ``orbit.log.name`` and ``orbit.log.size``."""
    prepared = prepare_body(body, limit_bytes, secrets, "log_field_kb")
    # ``default`` so an attribute of a type the port doesn't allow can't raise into the caller.
    text = json.dumps(prepared, ensure_ascii=False, default=_mark_unserialisable)
    size = len(text.encode()) + len(
        json.dumps(dict(attributes), default=_mark_unserialisable).encode()
    )
    if size <= LARGEST_RECORD:
        return PreparedRecord(name, text, attributes)
    ids = {key: value for key, value in attributes.items() if _is_id(value)}
    return PreparedRecord(
        RecordName.OVERSIZE,
        "",
        {**ids, AttributeKey.LOG_NAME: name, AttributeKey.LOG_SIZE: size},
    )


def _is_id(value: AttributeValue) -> bool:
    """Whether ``value`` is small enough to keep on an oversize record: a bool or a number, or a
    string of at most :data:`LONGEST_ID` bytes; never a sequence."""
    if isinstance(value, str):
        return len(value.encode()) <= LONGEST_ID
    return isinstance(value, bool | int | float)
