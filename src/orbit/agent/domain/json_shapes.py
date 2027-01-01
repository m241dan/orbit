from itertools import islice

from orbit.wording import ELLIPSIS

MAX_DEPTH = 5
MAX_KEYS = 16
MAX_ITEMS = 8
MAX_KEY_CHARACTERS = 40
MAX_SHAPE_CHARACTERS = 2000
FIRST_PRINTABLE = 0x20
SCALAR_NAMES: tuple[tuple[type, str], ...] = (
    (bool, "boolean"),
    (int, "number"),
    (float, "number"),
    (str, "string"),
    (type(None), "null"),
)


def describe_json_shape(value: object) -> str:
    """The key names and value types of the JSON ``value``, nested, holding none of its values."""
    shape = _describe(value, 0)
    if len(shape) <= MAX_SHAPE_CHARACTERS:
        return shape
    return shape[:MAX_SHAPE_CHARACTERS] + ELLIPSIS


def _describe(value: object, depth: int) -> str:
    match value:
        case dict():
            return _describe_object(value, depth)
        case list():
            return _describe_list(value, depth)
        case _:
            return _name_scalar(value)


def _describe_object(value: dict[object, object], depth: int) -> str:
    if value and depth >= MAX_DEPTH:
        return f"{{{ELLIPSIS}}}"
    fields = [
        f"{_quote_key(key)}: {_describe(item, depth + 1)}"
        for key, item in islice(value.items(), MAX_KEYS)
    ]
    return "{" + ", ".join([*fields, *_mark_more(len(value), MAX_KEYS)]) + "}"


def _describe_list(value: list[object], depth: int) -> str:
    if value and depth >= MAX_DEPTH:
        return f"[{ELLIPSIS}]"
    shapes = dict.fromkeys(_describe(item, depth + 1) for item in islice(value, MAX_ITEMS))
    return "[" + ", ".join([*shapes, *_mark_more(len(value), MAX_ITEMS)]) + "]"


def _mark_more(count: int, shown: int) -> list[str]:
    return [ELLIPSIS] if count > shown else []


def _quote_key(key: object) -> str:
    text = str(key)
    kept = text if len(text) <= MAX_KEY_CHARACTERS else text[:MAX_KEY_CHARACTERS] + ELLIPSIS
    return '"' + "".join(_escape(character) for character in kept) + '"'


def _escape(character: str) -> str:
    if character in '"\\':
        return "\\" + character
    if ord(character) < FIRST_PRINTABLE:
        return f"\\u{ord(character):04x}"
    return character


def _name_scalar(value: object) -> str:
    return next(
        (name for kind, name in SCALAR_NAMES if isinstance(value, kind)), type(value).__name__
    )
