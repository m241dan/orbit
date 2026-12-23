"""Preparing a string far longer than its limit: only a head and a tail slice are redacted, at
edges no secret can straddle, so the result is the cut full redaction gives but for the size the
marker names."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from orbit.tracing import cut_text, prepare_body, redact_text
from orbit.tracing.redaction import _EDGE_MARGIN, _EDGE_SEARCH, _is_edge

_PROPERTY_SETTINGS = settings(database=None, deadline=None)

LIMIT_BYTES = 1024
REACH = LIMIT_BYTES // 2 + _EDGE_MARGIN
LENGTH = 2 * (REACH + _EDGE_SEARCH) + 10_000
FILLER = "lorem ipsum dolor sit amet, consectetur\n"
KNOWN = "s3cr3t value, with spaces 42"
SECRETS = {KNOWN: "otlp-header"}
SHRINKING = ("q" * 200 + ". ") * 100
"""Known secrets with an edge after each, redacting to a fourteenth of their length."""
MARKER = re.compile(r"\n… [^\n]* cut by orbit's log_field_kb …\n")


def _unmarked(text: object) -> str:
    """``text``, a prepared string, with its cut marker's size left out."""
    assert isinstance(text, str)
    return MARKER.sub("\n… cut …\n", text)


def _fully_prepared(text: str, secrets: dict[str, str]) -> str:
    """``text`` redacted whole and then cut, as preparing it did before slices."""
    return cut_text(redact_text(text, secrets), LIMIT_BYTES, "log_field_kb")


def _filled(length: int) -> str:
    """``length`` characters of prose."""
    return (FILLER * (length // len(FILLER) + 1))[:length]


SHIFT = 128
SHORTENER = "G" * (_EDGE_MARGIN + len("[redacted:otlp-header]") + SHIFT)
"""A known secret this long, redacted to its 22-character marker, shortens a slice it starts or
ends by ``SHIFT`` more than ``_EDGE_MARGIN``, so the half of the slice kept reaches ``SHIFT``
past the first edge that would have done."""
STRADDLE_SECRETS = {KNOWN: "otlp-header", SHORTENER: "otlp-header"}
BEARER = "Authorization: Bearer" + " " * 40 + "eyJhbGciOi.payload.sig"
SK_ANT = " sk-ant-api03-" + "k" * 40 + " "
PRIVATE_KEY = "-----BEGIN RSA PRIVATE KEY-----" + "\nMIIEowIBAAKCAQEA" * 40
URL = " https://alice:" + "p" * 40 + "@git.example.com/repo.git "
SPLIT_URL = " https://alice:" + "p" * 200 + ",;" + "q" * 200 + "@git.example.com/repo.git "
"""A URL whose password's comma and semicolon are the only edges for ``SHIFT`` characters
either side."""


def _straddling(secret: str, at: int, edge: str) -> str:
    """``LENGTH`` characters of prose shortened at the ``edge`` end, with the boundary of the
    half kept falling at character ``at`` of ``secret``."""
    if edge == "head":
        start = REACH + SHIFT - at
        return SHORTENER + _filled(start - len(SHORTENER)) + secret + _filled(LENGTH - start)
    start = LENGTH - REACH - SHIFT - at
    rest = LENGTH - start - len(secret) - len(SHORTENER)
    return _filled(start) + secret + _filled(rest) + SHORTENER


@pytest.mark.parametrize(
    ("secret", "at", "hidden", "edge"),
    [
        (KNOWN, len(KNOWN) - 3, "s3cr3t", "head"),
        (KNOWN, KNOWN.index("spaces") + 1, "paces 42", "tail"),
        (SK_ANT, len(SK_ANT) - 2, "k" * 30, "head"),
        (SK_ANT, 2, "k" * 30, "tail"),
        (BEARER, len(BEARER) - 2, "eyJhbGciOi", "head"),
        (BEARER, BEARER.index("Bearer") + 20, "payload", "tail"),
        (PRIVATE_KEY, len(PRIVATE_KEY) // 2, "MIIEowIBAAKCAQEA", "head"),
        (PRIVATE_KEY, len(PRIVATE_KEY) // 2, "MIIEowIBAAKCAQEA", "tail"),
        (URL, URL.index("@") - 2, "p" * 30, "head"),
        (URL, URL.index("pppp") + 4, "p" * 30, "tail"),
        (SPLIT_URL, SPLIT_URL.index(","), "p" * 30, "head"),
        (SPLIT_URL, SPLIT_URL.index(";"), "q" * 30, "tail"),
    ],
    ids=[
        "known secret at the head edge",
        "known secret at the tail edge",
        "anthropic key at the head edge",
        "anthropic key at the tail edge",
        "bearer header at the head edge",
        "bearer header at the tail edge",
        "unended private key at the head edge",
        "unended private key at the tail edge",
        "url credential at the head edge",
        "url credential at the tail edge",
        "comma in a url password at the head edge",
        "semicolon in a url password at the tail edge",
    ],
)
def test_prepare_body_redacts_a_secret_straddling_a_slice_edge_of_a_long_string(
    secret: str, at: int, hidden: str, edge: str
) -> None:
    text = _straddling(secret, at, edge)

    prepared = prepare_body(text, LIMIT_BYTES, STRADDLE_SECRETS, "log_field_kb")

    assert isinstance(prepared, str)
    assert hidden not in prepared
    assert _unmarked(prepared) == _unmarked(_fully_prepared(text, STRADDLE_SECRETS))


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        ("see https://user:pa,ss@h/r", 19, False),
        ("see https://user:pa;ss@h/r", 19, False),
        ("see https://us,er:pass@h/r", 14, False),
        ("see https://u:p@s,s@h/r", 17, False),
        ("one, two", 3, True),
        ("https://h/a,b@c", 11, True),
        ("https://u:p, then@later", 11, True),
        ("https://u:p,q", 11, True),
        ("https://h?a,b@c", 11, True),
        ("https://u:p#a,b@c", 13, True),
        ("https://u:a,b?c@d", 11, True),
        ("https://u:a,b#c@d", 11, True),
        ('https://u"a,b@c', 11, True),
    ],
    ids=[
        "comma in a password",
        "semicolon in a password",
        "comma in a user",
        "comma after an at sign in a password",
        "comma in prose",
        "comma in a path",
        "comma before whitespace",
        "comma with no at sign after it",
        "comma after a question mark",
        "comma after a hash",
        "comma before a question mark",
        "comma before a hash",
        "comma after a quote",
    ],
)
def test_is_edge_refuses_a_comma_or_semicolon_only_inside_a_url_userinfo(
    text: str, position: int, expected: bool
) -> None:
    assert text[position] in ",;"
    assert _is_edge(text, position, ()) is expected


LONG_PASSWORD = "p" * (_EDGE_SEARCH + 900) + "," + "q" * (_EDGE_SEARCH + 900)
"""A password running past ``_EDGE_SEARCH`` on both sides of its comma, so the ``://`` and the
``@`` both lie beyond the edge search's reach."""
LONG_URL = " https://alice:" + LONG_PASSWORD + "@git.example.com/repo.git "


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        (_filled(100) + LONG_URL + _filled(LENGTH), "p" * 30),
        (_filled(LENGTH) + LONG_URL + _filled(100), "q" * 30),
    ],
    ids=["comma in the head's edge search", "comma in the tail's edge search"],
)
def test_prepare_body_redacts_a_url_password_longer_than_the_edge_search_around_a_comma(
    text: str, hidden: str
) -> None:
    prepared = prepare_body(text, LIMIT_BYTES, SECRETS, "log_field_kb")

    assert isinstance(prepared, str)
    assert hidden not in prepared
    assert _unmarked(prepared) == _unmarked(_fully_prepared(text, SECRETS))


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("https://u:" + "p" * (_EDGE_SEARCH + 10), "q@h/r", False),
        ("https://u:" + "p" * (_EDGE_SEARCH - 4), "q@h/r", False),
        ("https://u:p", "q" * (_EDGE_SEARCH + 10) + "@h/r", False),
        ("https://u:" + "p" * (_EDGE_SEARCH + 10) + " " + "p" * 10, "q@h/r", True),
        ("https://u:" + "p" * (_EDGE_SEARCH + 10) + "/" + "p" * 10, "q@h/r", True),
        ("p" * _EDGE_SEARCH, "q@h/r", True),
        ("https://u:p", "q" * 10 + " " + "q" * (_EDGE_SEARCH + 10) + "@h", True),
        ("https://u:p", "q" * (_EDGE_SEARCH - 10) + "[redacted:github-token]@h", False),
        ("https://u:[redacted:github-token]" + "p" * (_EDGE_SEARCH - 10), "q@h", False),
    ],
    ids=[
        "scheme beyond the edge search",
        "scheme cut by the edge search's start",
        "at sign beyond the edge search",
        "long run broken by a space",
        "long run broken by a slash",
        "run from the text's start",
        "long run broken by a space before the at sign",
        "marker cut by the edge search's end",
        "marker cut by the edge search's start",
    ],
)
def test_is_edge_refuses_a_comma_whose_url_userinfo_reaches_past_the_edge_search(
    before: str, after: str, expected: bool
) -> None:
    assert _is_edge(before + "," + after, len(before), ()) is expected


@pytest.mark.parametrize("middle", ["m", "é"], ids=["ascii", "non-ascii"])
def test_prepare_body_counts_the_unredacted_middle_of_a_long_string_in_bytes(middle: str) -> None:
    secret = "q" * 5000
    filling = (middle * 8 + " ") * 2000
    text = _filled(REACH + _EDGE_SEARCH) + filling + secret + filling + _filled(REACH)

    prepared = prepare_body(text, LIMIT_BYTES, {secret: "otlp-header"}, "log_field_kb")

    size = round((len(text.encode()) - LIMIT_BYTES) / 1024)
    assert isinstance(prepared, str)
    assert f"… {size} KB cut by orbit's log_field_kb …" in prepared


@pytest.mark.parametrize(
    ("text", "secrets"),
    [
        ("x" * LENGTH, SECRETS),
        (" " * LENGTH, SECRETS),
        ("-----BEGIN RSA PRIVATE KEY-----" + _filled(LENGTH), SECRETS),
        (_filled(LENGTH), {"lorem ipsum": "-----BEGIN RSA PRIVATE KEY-----"}),
        (SHRINKING + _filled(LENGTH), {"q" * 200: "k"}),
        (_filled(LENGTH) + SHRINKING, {"q" * 200: "k"}),
    ],
    ids=[
        "no edge to cut at",
        "only whitespace",
        "a private key before the tail",
        "a kind naming a private key",
        "a head redacted under half the limit at every edge tried",
        "a tail redacted under half the limit at every edge tried",
    ],
)
def test_prepare_body_redacts_a_long_string_whole_when_its_slices_cant_be_cut_safely(
    text: str, secrets: dict[str, str]
) -> None:
    prepared = prepare_body(text, LIMIT_BYTES, secrets, "log_field_kb")

    assert prepared == _fully_prepared(text, secrets)


_PIECES = (
    " ",
    "\n",
    ",",
    ";",
    "\\n",
    "%3D",
    '"',
    "'",
    ":",
    "=",
    "://",
    "@",
    "/",
    "x",
    "lorem",
    "abababab",
    "Authorization: Bearer ",
    "authorization=",
    "bearer",
    "Bearer s3cret-tok",
    "sk-ant-",
    "sk-",
    "abc123_-",
    "AKIA",
    "IOSFODNN7EXAMPLE",
    "ghp_",
    "xoxb-",
    "-----BEGIN RSA PRIVATE KEY-----",
    "-----END RSA PRIVATE KEY-----",
    "MIIabc==",
    KNOWN,
)
_PROPERTY_SECRETS = {
    KNOWN: "otlp-header",
    "abababab": "repeat",
    "babababa": "shifted",
    "Bearer s3cret-tok": "header",
}


def _joined_runs(drawn: bytes) -> str:
    """The runs ``drawn`` names, joined: each pair of bytes picks a piece and how many times,
    from 1 to 30, it repeats."""
    return "".join(
        _PIECES[piece % len(_PIECES)] * (count % 30 + 1)
        for piece, count in zip(drawn[::2], drawn[1::2], strict=False)
    )


_SIDES = st.binary(min_size=100, max_size=401).map(_joined_runs)
"""From 50 to 200 runs a side, drawn as bytes, which Hypothesis generates far faster than a list
of tuples; an odd byte at the end names no run."""


@_PROPERTY_SETTINGS
@given(head=_SIDES, tail=_SIDES)
def test_prepare_body_cuts_a_long_string_as_full_redaction_does_but_for_the_marker_size(
    head: str, tail: str
) -> None:
    text = head + _filled(2 * (REACH + _EDGE_SEARCH)) + tail

    prepared = prepare_body(text, LIMIT_BYTES, _PROPERTY_SECRETS, "log_field_kb")

    assert _unmarked(prepared) == _unmarked(_fully_prepared(text, _PROPERTY_SECRETS))
