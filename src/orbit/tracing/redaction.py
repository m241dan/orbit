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
from orbit.wording import join_ends, keep_ends

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

LARGEST_RECORD = 1024 * 1024

_EDGE_TRIES = 8

LONGEST_ID = 256

LONGEST_SPAN_TEXT = 4 * 1024

_SPAN_TEXT_LIMIT = "span text limit"

_SHORTEST_SECRET = 8

_TOKEN_START = r"(?:(?<![A-Za-z0-9_-])|(?<=\\[nrt\"'])|(?<=%[0-9A-Fa-f]{2}))"
_USERINFO_END = r"/\s?#\"'<>()\[\]{}\\"
_USERINFO_MARKER = r"\[redacted:[A-Za-z0-9_.-]+\]"
_USERINFO_CHAR = rf"(?:{_USERINFO_MARKER}|[^{_USERINFO_END}])"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(_TOKEN_START + r"sk-ant-[A-Za-z0-9_-]+"), "anthropic-key"),
    (re.compile(_TOKEN_START + r"sk-[A-Za-z0-9_-]{20,}"), "openai-key"),
    (re.compile(_TOKEN_START + r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]+"), "github-token"),
    (re.compile(_TOKEN_START + r"AKIA[0-9A-Z]{16}"), "aws-access-key"),
    (re.compile(_TOKEN_START + r"xox[bp]-[A-Za-z0-9-]+"), "slack-token"),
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
_KEY_BODY = re.compile(r"(?:[ \t]*(?:\r?\n|(?:\\r)?\\n)[A-Za-z0-9+/=:, \t-]+)*")

_KEY_START = "-----BEGIN"

_EDGE_MARGIN = 4096

_EDGE_SEARCH = 4096

_EDGE_CANDIDATE = ",;"
_USERINFO_BEFORE = re.compile(rf"://{_USERINFO_CHAR}*\Z")
_USERINFO_AFTER = re.compile(rf"{_USERINFO_CHAR}*@")
_USERINFO_RUN_BEFORE = re.compile(rf"(?:[A-Za-z0-9_.:-]*\])?{_USERINFO_CHAR}*")
_USERINFO_RUN_AFTER = re.compile(rf"{_USERINFO_CHAR}*(?:\[[A-Za-z0-9_.:-]*)?")
_BEARER_ANCHOR_ENDS = frozenset("nNrR\"'\\:=")

BEARER_KIND = "bearer-token"
BEARER_MARK = f"[redacted:{BEARER_KIND}]"

_BEARER = re.compile(r"(?i:(authorization\\?[\"']?\s*[:=]\s*\\?[\"']?bearer\s+))[^\s\"',;\\]+")
_BARE_BEARER = re.compile(r"(?i)(\bbearer\s+)[^\s\"',;]+")
_HEADER_CREDENTIAL = re.compile(r"^(\s*([A-Za-z][A-Za-z0-9._-]*\s+)?)[^\s\"',;]+")
_AUTHORIZATION_HEADERS = frozenset({"authorization", "proxy-authorization"})


def redact_text(text: str, secrets: Mapping[str, str]) -> str:
    """``text`` with every secret in ``secrets``, each mapped to its kind, and every match of a
    known secret pattern replaced by ``[redacted:<kind>]``."""
    known = _redact_known(text, secrets)
    keyless = _redact_private_keys(known)
    patterned = _redact_patterns(keyless)
    return _BEARER.sub(lambda match: f"{match.group(1)}{BEARER_MARK}", patterned)


def redact_bare_bearer(text: str) -> str:
    """``text`` with the credential after every ``Bearer``, any case, replaced by
    :data:`BEARER_MARK`, with or without ``Authorization:`` before it, where :func:`redact_text`
    needs the header."""
    return _BARE_BEARER.sub(lambda match: f"{match.group(1)}{BEARER_MARK}", text)


@dataclass(frozen=True)
class _KnownSecrets:
    usable: tuple[str, ...]
    pattern: re.Pattern[str] | None


@lru_cache(maxsize=16)
def _compile_known(secrets: frozenset[str]) -> _KnownSecrets:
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
    pattern = _compile_known(frozenset(secrets)).pattern
    if pattern is None:
        return text
    return pattern.sub(lambda match: f"[redacted:{secrets[match.group(0)]}]", text)


def _redact_private_keys(text: str) -> str:
    bounds = [0, *chain.from_iterable(_find_private_keys(text)), len(text)]
    kept = (text[start:stop] for start, stop in zip(bounds[::2], bounds[1::2], strict=True))
    return "[redacted:private-key]".join(kept)


def _find_private_keys(text: str) -> Iterator[tuple[int, int]]:
    ends = [(match.start(), match.end()) for match in _KEY_END.finditer(text)]
    position = 0
    while (begin := _KEY_BEGIN.search(text, position)) is not None:
        position = _find_private_key_end(text, begin.end(), ends)
        yield begin.start(), position


def _find_private_key_end(text: str, body_start: int, ends: list[tuple[int, int]]) -> int:
    index = bisect_left(ends, (body_start, 0))
    if index < len(ends):
        return ends[index][1]
    body = _KEY_BODY.match(text, body_start)
    assert body is not None, "_KEY_BODY matches the empty string"
    return body.end()


def _redact_patterns(text: str) -> str:
    return reduce(
        lambda redacted, entry: entry[0].sub(f"[redacted:{entry[1]}]", redacted), _PATTERNS, text
    )


def cut_text(text: str, limit_bytes: int, setting: str) -> str:
    """``text`` whole if ``limit_bytes`` is 0, else cut as :func:`keep_ends` says, the marker naming
    ``setting``."""
    return text if limit_bytes == 0 else keep_ends(text, limit_bytes, setting)


type _Slice = tuple[int, bytes]


@dataclass(frozen=True)
class _Slicing:
    text: str
    half: int
    secrets: Mapping[str, str]
    usable: tuple[str, ...]


def _cut_slices(
    text: str, limit_bytes: int, secrets: Mapping[str, str], setting: str
) -> str | None:
    slices = None if limit_bytes == 0 else _find_slices(text, limit_bytes // 2, secrets)
    if slices is None:
        return None
    (head_end, head), (tail_start, tail) = slices
    half = limit_bytes // 2
    middle = text[head_end:tail_start]
    middle_bytes = len(middle) if middle.isascii() else len(middle.encode())
    cut_bytes = len(head) + middle_bytes + len(tail) - 2 * half
    return join_ends(head[:half], cut_bytes, tail[len(tail) - half :], setting)


def _find_slices(text: str, half: int, secrets: Mapping[str, str]) -> tuple[_Slice, _Slice] | None:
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
    text = slicing.text
    end = _find_edge(text, range(start, min(start + _EDGE_SEARCH, len(text))), slicing.usable)
    if end is None:
        return None
    head = redact_text(text[:end], slicing.secrets).encode()
    if len(head) >= slicing.half:
        return end, head
    return None if tries == 1 else _find_head(slicing, end + slicing.half - len(head), tries - 1)


def _find_tail(slicing: _Slicing, start: int, tries: int) -> _Slice | None:
    text = slicing.text
    begin = _find_edge(text, range(start, max(start - _EDGE_SEARCH, 0), -1), slicing.usable)
    if begin is None:
        return None
    tail = redact_text(text[begin:], slicing.secrets).encode()
    if len(tail) >= slicing.half:
        return begin, tail
    return None if tries == 1 else _find_tail(slicing, begin - slicing.half + len(tail), tries - 1)


def _can_hold_key(text: str, stop: int, secrets: Mapping[str, str]) -> bool:
    return text.find(_KEY_START, 0, stop) != -1 or any(
        _KEY_START in kind for kind in secrets.values()
    )


def _find_edge(text: str, positions: range, usable: Sequence[str]) -> int | None:
    return next((position for position in positions if _is_edge(text, position, usable)), None)


def _is_edge(text: str, position: int, usable: Sequence[str]) -> bool:
    character = text[position]
    is_candidate = (character in _EDGE_CANDIDATE and not _is_inside_userinfo(text, position)) or (
        character.isspace() and _is_outside_bearer_header(text, position)
    )
    return is_candidate and not any(
        text.find(secret, max(position - len(secret), 0), position + len(secret)) != -1
        for secret in usable
    )


def _is_outside_bearer_header(text: str, position: int) -> bool:
    before = text[max(position - _EDGE_SEARCH, 0) : position].rstrip()
    return before != "" and before[-1] not in _BEARER_ANCHOR_ENDS


def _is_inside_userinfo(text: str, position: int) -> bool:
    return _can_follow_scheme(text, position) and _can_precede_at(text, position)


def _can_follow_scheme(text: str, position: int) -> bool:
    before = text[max(position - _EDGE_SEARCH - 2, 0) : position]
    return _USERINFO_BEFORE.search(before) is not None or (
        position > _EDGE_SEARCH
        and _USERINFO_RUN_BEFORE.fullmatch(text, position - _EDGE_SEARCH, position) is not None
    )


def _can_precede_at(text: str, position: int) -> bool:
    end = position + _EDGE_SEARCH
    return _USERINFO_AFTER.match(text, position, end) is not None or (
        end < len(text) and _USERINFO_RUN_AFTER.fullmatch(text, position, end) is not None
    )


def prepare_body(
    value: object, limit_bytes: int, secrets: Mapping[str, str], setting: str
) -> object:
    """``value`` with every string in it, however deeply nested, redacted and cut as
    :func:`redact_text` and :func:`cut_text` say, authorization headers' credentials redacted
    too, and anything JSON can't hold turned into a marker or its ``str``, so no secret passes
    unseen and no value is lost. A string far longer than the limit has only its head and tail
    redacted, so the cost stays in proportion to the limit."""
    return _prepare(value, _Preparing(limit_bytes, secrets, setting))


@dataclass(frozen=True)
class _Preparing:
    limit_bytes: int
    secrets: Mapping[str, str]
    setting: str
    open_ids: frozenset[int] = frozenset()


def _prepare(value: object, preparing: _Preparing) -> object:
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
    return {
        prepared_key: _prepare_header(key, item, preparing)
        for (key, item), prepared_key in zip(
            value.items(), _prepare_keys(tuple(value)), strict=True
        )
    }


def _prepare_text(text: str, preparing: _Preparing) -> str:
    limit_bytes, secrets, setting = preparing.limit_bytes, preparing.secrets, preparing.setting
    sliced = _cut_slices(text, limit_bytes, secrets, setting)
    return (
        sliced if sliced is not None else cut_text(redact_text(text, secrets), limit_bytes, setting)
    )


def cut_span_text(text: str) -> str:
    """``text`` redacted and cut to :data:`LONGEST_SPAN_TEXT` bytes as :func:`prepare_body` cuts a
    string, for a span's error, which no log record's field limit reaches."""
    return _prepare_text(text, _Preparing(LONGEST_SPAN_TEXT, {}, _SPAN_TEXT_LIMIT))


def _mark_cycle(value: object) -> str:
    return f"[cycle: {type(value).__name__}]"


def _mark_unserialisable(value: object) -> str:
    return f"[unserialisable: {type(value).__name__}]"


def _prepare_keys(keys: Sequence[object]) -> tuple[object, ...]:
    kept = frozenset(key for key in keys if _is_json_key(key))
    start: tuple[tuple[object, ...], frozenset[object]] = ((), kept)
    prepared, _ = reduce(_add_key, keys, start)
    return prepared


def _add_key(
    state: tuple[tuple[object, ...], frozenset[object]], key: object
) -> tuple[tuple[object, ...], frozenset[object]]:
    prepared, taken = state
    if _is_json_key(key):
        return (*prepared, key), taken
    marker = next(
        numbered for number in count(1) if (numbered := _number_marker(key, number)) not in taken
    )
    return (*prepared, marker), taken | {marker}


def _is_json_key(key: object) -> bool:
    return isinstance(key, str | int | float | None)


def _number_marker(key: object, number: int) -> str:
    return (
        _mark_unserialisable(key)
        if number == 1
        else f"[unserialisable: {type(key).__name__} #{number}]"
    )


def _prepare_other(value: object, preparing: _Preparing) -> object:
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
    return sorted(
        (_prepare(item, preparing) for item in value),
        key=lambda prepared: json.dumps(prepared, default=repr),
    )


def _prepare_dataclass(value: DataclassInstance, preparing: _Preparing) -> object:
    return _prepare(
        {field.name: getattr(value, field.name) for field in fields(value) if field.repr},
        preparing,
    )


def _prepare_header(name: object, value: object, preparing: _Preparing) -> object:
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
    text = name.decode(errors="replace") if isinstance(name, bytes | bytearray) else name
    return isinstance(text, str) and text.lower() in _AUTHORIZATION_HEADERS


def _redact_header(value: object) -> object:
    text = value.decode(errors="replace") if isinstance(value, bytes | bytearray) else value
    if not isinstance(text, str):
        return value
    return _HEADER_CREDENTIAL.sub(_replace_credential, text)


def _replace_credential(match: re.Match[str]) -> str:
    scheme = (match.group(2) or "").strip().lower()
    kind = BEARER_KIND if scheme == "bearer" else "authorization-credential"
    return f"{match.group(1)}[redacted:{kind}]"


def _prepare_sequence(
    value: Sequence[object], preparing: _Preparing
) -> tuple[object, ...] | list[object]:
    items = (
        (_prepare(value[0], preparing), _prepare_header(value[0], value[1], preparing))
        if len(value) == 2
        else (_prepare(item, preparing) for item in value)
    )
    return tuple(items) if isinstance(value, tuple) else list(items)


@dataclass(frozen=True)
class PreparedRecord:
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
    """The record with ``body`` prepared as :func:`prepare_body` says, as JSON text; if it and
    ``attributes`` take over :data:`LARGEST_RECORD` bytes, a :data:`RecordName.OVERSIZE` record
    keeping only the short attributes in its place."""
    prepared = prepare_body(body, limit_bytes, secrets, "log_field_kb")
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
    if isinstance(value, str):
        return len(value.encode()) <= LONGEST_ID
    return isinstance(value, bool | int | float)
