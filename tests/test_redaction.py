import json
import time
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

import pytest

from orbit.tracing import (
    LARGEST_RECORD,
    LONGEST_SPAN_TEXT,
    Attributes,
    PreparedRecord,
    RecordName,
    cut_span_text,
    cut_text,
    prepare_body,
    prepare_record,
    redact_text,
)
from orbit.tracing.redaction import BEARER_MARK, redact_bare_bearer

GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5" * 3 + "f6G7h8"
PRIVATE_KEY = (
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nabcdef==\n-----END RSA PRIVATE KEY-----"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("key sk-ant-api03-abcdefghijklmnop", "key [redacted:anthropic-key]"),
        ("key sk-abcdefghij0123456789_-", "key [redacted:openai-key]"),
        ("token=" + GITHUB_TOKEN, "token=[redacted:github-token]"),
        ("pat github_pat_11ABCDEFG_xyz", "pat [redacted:github-token]"),
        ("gho_abc ghu_abc ghs_abc ghr_abc", " ".join(["[redacted:github-token]"] * 4)),
        ("id AKIAIOSFODNN7EXAMPLE.", "id [redacted:aws-access-key]."),
        ("xoxb-123-abc and xoxp-456-def", "[redacted:slack-token] and [redacted:slack-token]"),
        (f"before\n{PRIVATE_KEY}\nafter", "before\n[redacted:private-key]\nafter"),
        (
            "Authorization: Bearer abc.def.ghi",
            "Authorization: Bearer [redacted:bearer-token]",
        ),
        (
            "authorization: bearer abc.def.ghi rest",
            "authorization: bearer [redacted:bearer-token] rest",
        ),
        (
            '"Authorization: Bearer abc.def", next',
            '"Authorization: Bearer [redacted:bearer-token]", next',
        ),
        ("Authorization: Bearer abc;x", "Authorization: Bearer [redacted:bearer-token];x"),
        ("Authorization: Bearer abc,x", "Authorization: Bearer [redacted:bearer-token],x"),
        (
            '{"Authorization": "Bearer eyJabc.def"}',
            '{"Authorization": "Bearer [redacted:bearer-token]"}',
        ),
        (
            "{'Authorization': 'Bearer eyJabc.def'}",
            "{'Authorization': 'Bearer [redacted:bearer-token]'}",
        ),
        (
            r"{\"Authorization\": \"Bearer eyJabc.def\"}",
            r"{\"Authorization\": \"Bearer [redacted:bearer-token]\"}",
        ),
        (
            r"{\'Authorization\': \'Bearer eyJabc.def\'}",
            r"{\'Authorization\': \'Bearer [redacted:bearer-token]\'}",
        ),
        ("authorization=Bearer tok", "authorization=Bearer [redacted:bearer-token]"),
        ("Authorization: Bearer tok rest", "Authorization: Bearer [redacted:bearer-token] rest"),
        ("authorization: bearer tok", "authorization: bearer [redacted:bearer-token]"),
        (
            f"{PRIVATE_KEY}\nmiddle\n{PRIVATE_KEY}",
            "[redacted:private-key]\nmiddle\n[redacted:private-key]",
        ),
    ],
)
def test_redact_text_replaces_each_secret_pattern_with_its_kind(text: str, expected: str) -> None:
    assert redact_text(text, {}) == expected


@pytest.mark.parametrize("text", ["got Bearer abc back", "bearer: x", "token Bearer x"])
def test_redact_text_leaves_a_bearer_token_without_an_authorization_header(text: str) -> None:
    assert redact_text(text, {}) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("got Bearer abc.def-123 back", f"got Bearer {BEARER_MARK} back"),
        ("BEARER abc;x", f"BEARER {BEARER_MARK};x"),
        ("'Bearer abc', then bearer def", f"'Bearer {BEARER_MARK}', then bearer {BEARER_MARK}"),
        ("Authorization: Bearer abc", f"Authorization: Bearer {BEARER_MARK}"),
        (f"Authorization: Bearer {BEARER_MARK}", f"Authorization: Bearer {BEARER_MARK}"),
        ("unbearerable abc", "unbearerable abc"),
        ("no token here", "no token here"),
    ],
)
def test_redact_bare_bearer_redacts_every_bearer_token(text: str, expected: str) -> None:
    assert redact_bare_bearer(text) == expected


def test_the_bearer_mark_is_the_one_redact_text_writes() -> None:
    assert redact_text("Authorization: Bearer abc", {}) == f"Authorization: Bearer {BEARER_MARK}"
    assert BEARER_MARK == "[redacted:bearer-token]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\nhkiG9w0BAQEFAASC\n\nPlain prose here.",
            "[redacted:private-key]\n\nPlain prose here.",
        ),
        (
            "before -----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk=\n… 3 KB cut …\nend",
            "before [redacted:private-key]\n… 3 KB cut …\nend",
        ),
        ("-----BEGIN EC PRIVATE KEY-----", "[redacted:private-key]"),
        (
            "-----BEGIN PRIVATE KEY-----\r\nMIIEvQIBADANBgkq\r\nhkiG9w0BAQEFAASC\r\n"
            "\r\nPlain prose.",
            "[redacted:private-key]\r\n\r\nPlain prose.",
        ),
        (
            "-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n"
            "DEK-Info: AES-128-CBC,AB12\nMIIEowIBAAKCAQEA\n\nPlain prose.",
            "[redacted:private-key]\n\nPlain prose.",
        ),
        (
            "-----BEGIN PRIVATE KEY-----  \nMIIEvQIB\tADANBgkq  \nhkiG9w0BAQEFAASC\n\nPlain prose.",
            "[redacted:private-key]\n\nPlain prose.",
        ),
    ],
)
def test_redact_text_redacts_a_private_key_without_its_end_line_to_the_end_of_its_body(
    text: str, expected: str
) -> None:
    assert redact_text(text, {}) == expected


def test_redact_text_redacts_a_json_escaped_private_key_body_up_to_a_real_blank_line() -> None:
    text = r'"-----BEGIN PRIVATE KEY-----\nMIIEvAAAA\r\nBBBB' + "\n\nPlain prose here."

    assert redact_text(text, {}) == '"[redacted:private-key]\n\nPlain prose here.'


def test_redact_text_redacts_an_encrypted_private_key_with_a_blank_line_whole() -> None:
    key = (
        "-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,AB12\n"
        "\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"
    )

    assert redact_text(f"a\n{key}\nb", {}) == "a\n[redacted:private-key]\nb"


@pytest.mark.parametrize("separator", ["\n", "\n\n"])
def test_redact_text_redacts_megabytes_of_unended_private_key_markers_quickly(
    separator: str,
) -> None:
    text = ("-----BEGIN RSA PRIVATE KEY-----" + separator) * 100_000
    started = time.perf_counter()

    redacted = redact_text(text, {})

    assert time.perf_counter() - started < 5
    assert "BEGIN" not in redacted


@pytest.mark.parametrize(
    "text",
    [
        "commit 8f44c621a1b2c3d4e5f60718293a4b5c6d7e8f90",
        "task 123e4567-e89b-12d3-a456-426614174000",
        "sk-short and a task-list and AKIA123",
        "ordinary words about a desk",
        "see risk-assessment-framework-v2",
        "task-management-service-api",
        "mask-rcnn-resnet50-fpn-coco",
        "mask-ant-design-system",
        "task-ant-runner",
        "Xsk-abcdefghij0123456789",
        "a_sk-abcdefghij0123456789 xAKIAIOSFODNN7EXAMPLE 1ghp_abc -xoxb-123",
    ],
)
def test_redact_text_leaves_shas_uuids_and_ordinary_words(text: str) -> None:
    assert redact_text(text, {}) == text


@pytest.mark.parametrize(
    ("text", "secrets", "expected"),
    [
        ("x s3cr3tvalue1 y", {"s3cr3tvalue1": "otlp-header"}, "x [redacted:otlp-header] y"),
        ("x abc y", {"abc": "otlp-header"}, "x abc y"),
        ("x y", {"": "otlp-header"}, "x y"),
        (
            "a tok-12345678-long b tok-12345678",
            {"tok-12345678": "orbit-token", "tok-12345678-long": "otlp-header"},
            "a [redacted:otlp-header] b [redacted:orbit-token]",
        ),
    ],
)
def test_redact_text_replaces_known_secrets_of_eight_characters_or_more(
    text: str, secrets: dict[str, str], expected: str
) -> None:
    assert redact_text(text, secrets) == expected


@pytest.mark.parametrize(
    ("secret", "kind"),
    [
        ("sk-abcdefghij0123456789", "openai-key"),
        ("sk-ant-api03-abcdefghijklmnop", "anthropic-key"),
        (GITHUB_TOKEN, "github-token"),
        ("AKIAIOSFODNN7EXAMPLE", "aws-access-key"),
        ("xoxb-123-abc", "slack-token"),
    ],
)
@pytest.mark.parametrize(
    "before",
    [
        "",
        "key ",
        "key=",
        'key "',
        "key:",
        "\t",
        r"a\n",
        r"x\t",
        r"a\r",
        r"k\"",
        r"k\'",
        "k%3D",
        "k%22",
    ],
)
def test_redact_text_replaces_a_secret_pattern_at_a_token_start(
    secret: str, kind: str, before: str
) -> None:
    assert redact_text(f"{before}{secret}", {}) == f"{before}[redacted:{kind}]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "https://alice:s3cretPassw0rd@git.example.com/repo.git",
            "https://[redacted:url-credential]@git.example.com/repo.git",
        ),
        (
            "https://oauth2:glpat-AbCdEf0123456789xyz@gitlab.com/o/r.git",
            "https://[redacted:url-credential]@gitlab.com/o/r.git",
        ),
        (
            '{"type": "add_workspace", "url": "https://u:p4ss@h.example/r.git"}',
            '{"type": "add_workspace", "url": "https://[redacted:url-credential]@h.example/r.git"}',
        ),
        (
            "Can't clone https://u:p@h/r.git: denied",
            "Can't clone https://[redacted:url-credential]@h/r.git: denied",
        ),
        ("https://:tok3n@h/r", "https://[redacted:url-credential]@h/r"),
        ("https://u:pa:ss@h/r", "https://[redacted:url-credential]@h/r"),
        ("https://u:pa,ss@h/r", "https://[redacted:url-credential]@h/r"),
        ("https://u:pa;ss@h/r", "https://[redacted:url-credential]@h/r"),
        ("https://us,er:pw@h/r", "https://[redacted:url-credential]@h/r"),
        ("https://u:p@ss@h/r", "https://[redacted:url-credential]@h/r"),
        (
            '{"url": "https://alice:pa,ss@h.example/r.git"}',
            '{"url": "https://[redacted:url-credential]@h.example/r.git"}',
        ),
        (
            "Can't clone https://alice:se;cr@t@h/r.git: denied",
            "Can't clone https://[redacted:url-credential]@h/r.git: denied",
        ),
        (
            f"https://{GITHUB_TOKEN}:x-oauth-basic@github.com/o/r",
            "https://[redacted:url-credential]@github.com/o/r",
        ),
        (
            '{"url":"https://u:p@h.example","email":"me@x.org"}',
            '{"url":"https://[redacted:url-credential]@h.example","email":"me@x.org"}',
        ),
        (
            '<a href="https://u:p@h">me@x.org</a>',
            '<a href="https://[redacted:url-credential]@h">me@x.org</a>',
        ),
        ("https://u:p@h/a@b", "https://[redacted:url-credential]@h/a@b"),
        ("https://u:p@h?x=a@b", "https://[redacted:url-credential]@h?x=a@b"),
        ("https://u:p@h#a@b", "https://[redacted:url-credential]@h#a@b"),
        ("https://u:p@h then x@y", "https://[redacted:url-credential]@h then x@y"),
        ("https://u:p@ss@h/r", "https://[redacted:url-credential]@h/r"),
    ],
)
def test_redact_text_replaces_the_userinfo_of_a_url_with_a_password(
    text: str, expected: str
) -> None:
    assert redact_text(text, {}) == expected


@pytest.mark.parametrize(
    "text",
    [
        "ssh://git@host/repo",
        "git@github.com:o/r.git",
        "https://host/repo",
        "user@host:path",
        "https://alice@host/repo",
        "plain a:b@c text",
        "https://host/a:b@c",
        "https://u:@host/r",
        "https://u:p, then@later",
    ],
)
def test_redact_text_leaves_urls_without_a_password(text: str) -> None:
    assert redact_text(text, {}) == text


@pytest.mark.parametrize(
    ("secret", "expected"),
    [("abcdefgh", "x [redacted:otlp-header] y"), ("abcdefg", "x abcdefg y")],
)
def test_redact_text_replaces_known_secrets_from_exactly_eight_characters(
    secret: str, expected: str
) -> None:
    assert redact_text(f"x {secret} y", {secret: "otlp-header"}) == expected


def test_cut_text_keeps_the_first_and_last_half_of_the_limit_around_a_marker() -> None:
    text = "h" * (150 * 1024) + "t" * (150 * 1024)

    cut = cut_text(text, 128 * 1024, "log_field_kb")

    assert cut == "h" * (64 * 1024) + "\n… 172 KB cut by orbit's log_field_kb …\n" + "t" * (
        64 * 1024
    )


@pytest.mark.parametrize(
    ("text", "limit_bytes"),
    [("x" * 300 * 1024, 0), ("short", 5), ("", 10)],
)
def test_cut_text_returns_text_whole_under_the_limit_or_when_unlimited(
    text: str, limit_bytes: int
) -> None:
    assert cut_text(text, limit_bytes, "log_field_kb") == text


@pytest.mark.parametrize(
    ("text", "limit_bytes", "expected"),
    [
        ("aé" + "x" * 20 + "éb", 4, "a\n… 22 bytes cut by orbit's s …\nb"),
        ("x" * (3 * 1024 * 1024), 2, "x\n… 3 MB cut by orbit's s …\nx"),
        ("x" * (1023 + 2), 2, "x\n… 1023 bytes cut by orbit's s …\nx"),
        ("x" * (1024 + 2), 2, "x\n… 1 KB cut by orbit's s …\nx"),
        ("x" * (1024 * 1024 + 2), 2, "x\n… 1 MB cut by orbit's s …\nx"),
    ],
)
def test_cut_text_drops_a_character_split_at_the_cut_and_names_the_size(
    text: str, limit_bytes: int, expected: str
) -> None:
    assert cut_text(text, limit_bytes, "s") == expected


def test_cut_span_text_keeps_the_ends_of_a_long_text_around_a_marker_naming_the_span_limit() -> (
    None
):
    half = LONGEST_SPAN_TEXT // 2
    text = "h" * LONGEST_SPAN_TEXT + "t" * LONGEST_SPAN_TEXT

    cut = cut_span_text(text)

    assert cut == "h" * half + "\n… 4 KB cut by orbit's span text limit …\n" + "t" * half


@pytest.mark.parametrize("text", ["", "short", "x" * LONGEST_SPAN_TEXT])
def test_cut_span_text_keeps_a_text_within_the_limit_whole(text: str) -> None:
    assert cut_span_text(text) == text


def test_cut_span_text_redacts_the_secrets_a_text_shows() -> None:
    assert cut_span_text(f"token {GITHUB_TOKEN} leaked") == "token [redacted:github-token] leaked"


def test_prepare_body_redacts_and_cuts_nested_strings_and_leaves_keys_and_other_values() -> None:
    body = {"a": [{"b": "s3cr3tvalue1 " + "x" * 100}], "n": 3, "f": 1.5, "ok": True, "none": None}

    prepared = prepare_body(body, 40, {"s3cr3tvalue1": "otlp-header"}, "log_field_kb")

    assert prepared == {
        "a": [{"b": "[redacted:otlp-heade\n… 83 bytes cut by orbit's log_field_kb …\n" + "x" * 20}],
        "n": 3,
        "f": 1.5,
        "ok": True,
        "none": None,
    }


def test_prepare_body_redacts_a_secret_straddling_the_cut_whole() -> None:
    secret = "sk-ant-" + "k" * 40

    prepared = prepare_body("y" * 10 + f" {secret} " + "z" * 10, 50, {}, "log_field_kb")

    assert prepared == "y" * 10 + " [redacted:anthropic-key] " + "z" * 10


def test_prepare_body_redacts_the_strings_in_a_tuple_and_returns_a_tuple() -> None:
    prepared = prepare_body(("ok", "Authorization: Bearer abc"), 0, {}, "log_field_kb")

    assert prepared == ("ok", "Authorization: Bearer [redacted:bearer-token]")


def test_prepare_body_redacts_a_tuple_in_a_dict_in_a_list() -> None:
    body = [{"argv": ("claude", ("--key", "sk-ant-api03-abcdefghijklmnop"))}]

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == [{"argv": ("claude", ("--key", "[redacted:anthropic-key]"))}]


def test_prepare_body_redacts_the_first_item_of_a_two_item_tuple() -> None:
    prepared = prepare_body(("sk-ant-api03-abcdefghijklmnop", "x"), 0, {}, "log_field_kb")

    assert prepared == ("[redacted:anthropic-key]", "x")


def test_prepare_body_cuts_the_first_item_of_a_two_item_list() -> None:
    prepared = prepare_body(["h" * 30 + "t" * 30, "x"], 10, {}, "log_field_kb")

    assert prepared == ["hhhhh\n… 50 bytes cut by orbit's log_field_kb …\nttttt", "x"]


def test_prepare_body_redacts_a_mapping_proxy_into_a_dict() -> None:
    body = MappingProxyType({"token": GITHUB_TOKEN, "n": 1})

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {"token": "[redacted:github-token]", "n": 1}


def test_prepare_body_returns_another_sequence_as_a_list_and_bytes_as_a_type_marker() -> None:
    body = {"items": range(2), "raw": b"sk-ant-api03-abcdefghijklmnop", "buf": bytearray(b"x")}

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {
        "items": [0, 1],
        "raw": "[unserialisable: bytes]",
        "buf": "[unserialisable: bytearray]",
    }


def test_prepare_body_leaves_a_known_secret_in_bytes_out_of_the_marker() -> None:
    secret = "it's-a-s3cr3t\u00e9"

    prepared = prepare_body({"raw": secret.encode()}, 0, {secret: "otlp-header"}, "log_field_kb")

    assert prepared == {"raw": "[unserialisable: bytes]"}


def test_prepare_body_keeps_json_keys_and_marks_any_other_key_with_its_type() -> None:
    body = {"s": 1, 2: 2, 1.5: 3, True: 4, None: 5, ("a", 1): 6, b"k": 7}

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {
        "s": 1,
        2: 2,
        1.5: 3,
        True: 4,
        None: 5,
        "[unserialisable: tuple]": 6,
        "[unserialisable: bytes]": 7,
    }


def test_prepare_body_numbers_the_markers_of_colliding_keys_so_every_value_survives() -> None:
    body = {("a", 1): "x", ("b", 2): "y", ("c", 3): "z"}

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {
        "[unserialisable: tuple]": "x",
        "[unserialisable: tuple #2]": "y",
        "[unserialisable: tuple #3]": "z",
    }


def test_prepare_body_keeps_a_string_key_equal_to_a_marker_and_numbers_the_marker() -> None:
    body = {("a", 1): "x", "[unserialisable: tuple]": "s", "[unserialisable: tuple #2]": "t"}

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {
        "[unserialisable: tuple #3]": "x",
        "[unserialisable: tuple]": "s",
        "[unserialisable: tuple #2]": "t",
    }


@pytest.mark.parametrize("key", ["Authorization", "AUTHORIZATION", "authorization"])
def test_prepare_body_redacts_a_bearer_token_under_an_authorization_key(key: str) -> None:
    prepared = prepare_body({"headers": {key: "Bearer eyJabc.def"}}, 0, {}, "log_field_kb")

    assert prepared == {"headers": {key: "Bearer [redacted:bearer-token]"}}


def test_prepare_body_redacts_a_bearer_token_in_an_authorization_header_pair() -> None:
    prepared = prepare_body([("authorization", "Bearer eyJabc.def")], 0, {}, "log_field_kb")

    assert prepared == [("authorization", "Bearer [redacted:bearer-token]")]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            [(b"authorization", b"Bearer eyJabc.def")],
            [("[unserialisable: bytes]", "Bearer [redacted:bearer-token]")],
        ),
        (
            {"Authorization": ["Bearer eyJabc.def"]},
            {"Authorization": ["Bearer [redacted:bearer-token]"]},
        ),
        (
            {"Authorization": (b"Bearer eyJabc.def", "Bearer eyJghi.jkl")},
            {"Authorization": ("Bearer [redacted:bearer-token]", "Bearer [redacted:bearer-token]")},
        ),
        (
            {"Authorization": b"Bearer eyJabc.def"},
            {"Authorization": "Bearer [redacted:bearer-token]"},
        ),
        (
            {"Authorization": " Bearer eyJabc.def"},
            {"Authorization": " Bearer [redacted:bearer-token]"},
        ),
        (
            {"Authorization": "Basic dXNlcjpwYXNz"},
            {"Authorization": "Basic [redacted:authorization-credential]"},
        ),
        ({"Authorization": "eyJabc.def"}, {"Authorization": "[redacted:authorization-credential]"}),
        (
            {"Authorization": "bearer eyJabc.def"},
            {"Authorization": "bearer [redacted:bearer-token]"},
        ),
        (
            {"Authorization": "BEARER eyJabc.def"},
            {"Authorization": "BEARER [redacted:bearer-token]"},
        ),
        (
            {"Authorization": "Bearer abc, rest"},
            {"Authorization": "Bearer [redacted:bearer-token], rest"},
        ),
        (
            {"Proxy-Authorization": "Bearer eyJabc.def"},
            {"Proxy-Authorization": "Bearer [redacted:bearer-token]"},
        ),
        (
            [("PROXY-AUTHORIZATION", "Basic dXNlcjpwYXNz")],
            [("PROXY-AUTHORIZATION", "Basic [redacted:authorization-credential]")],
        ),
        (
            {"Authorization": ["Bearer eyJabc.def", 3]},
            {"Authorization": ["Bearer [redacted:bearer-token]", 3]},
        ),
    ],
)
def test_prepare_body_redacts_the_credential_of_every_authorization_header_shape(
    body: object, expected: object
) -> None:
    assert prepare_body(body, 0, {}, "log_field_kb") == expected


def test_prepare_body_cuts_an_authorization_value_after_redacting_it() -> None:
    prepared = prepare_body({"Authorization": "Bearer " + "t" * 100}, 40, {}, "log_field_kb")

    assert prepared == {"Authorization": "Bearer [redacted:bearer-token]"}


@pytest.mark.parametrize(
    "body",
    [
        {"token": "Bearer x"},
        [("token", "Bearer x")],
        [("authorization", "Bearer x", "extra")],
        {"Authorization": 3},
        [("authorization", 3)],
    ],
)
def test_prepare_body_leaves_a_bearer_value_outside_an_authorization_header(body: object) -> None:
    assert prepare_body(body, 0, {}, "log_field_kb") == body


@dataclass(frozen=True)
class _Credentials:
    key: str


@dataclass(frozen=True)
class _Request:
    raw: bytes
    note: str


class _Opaque:
    def __str__(self) -> str:
        return "Opaque(sk-" + "a" * 30 + ")"


def test_prepare_body_prepares_a_frozenset_item_by_item_as_a_list() -> None:
    prepared = prepare_body(
        {"argv": frozenset({"Authorization: Bearer abc"})}, 0, {}, "log_field_kb"
    )

    assert prepared == {"argv": ["Authorization: Bearer [redacted:bearer-token]"]}


def test_prepare_body_turns_bytes_in_a_frozenset_into_the_marker() -> None:
    prepared = prepare_body(
        {"s": frozenset({b"Authorization:\tBearer tok123"})}, 0, {}, "log_field_kb"
    )

    assert prepared == {"s": ["[unserialisable: bytes]"]}
    assert "tok123" not in json.dumps(prepared)


def test_prepare_body_prepares_a_set_the_same_whatever_its_insertion_order() -> None:
    names = [f"name-{index}" for index in range(50)]

    first = prepare_body(set(names), 0, {}, "log_field_kb")
    second = prepare_body(set(reversed(names)), 0, {}, "log_field_kb")

    assert first == second == sorted(names, key=json.dumps)


def test_prepare_body_sorts_a_set_of_mixed_items_by_their_json() -> None:
    prepared = prepare_body({2, "b", None}, 0, {}, "log_field_kb")

    assert prepared == ["b", 2, None]


def test_prepare_body_prepares_a_dataclass_as_a_mapping_of_its_fields() -> None:
    secret = "pässwörd-secret"
    prepared = prepare_body(
        _Request(secret.encode(), f"{secret} sk-{'a' * 30} " + "x" * 40),
        30,
        {secret: "password"},
        "log_field_kb",
    )

    assert prepared == {
        "raw": "[unserialisable: bytes]",
        "note": "[redacted:passw\n… 52 bytes cut by orbit's log_field_kb …\nxxxxxxxxxxxxxxx",
    }


def test_prepare_body_redacts_a_key_in_a_dataclass_field() -> None:
    prepared = prepare_body(_Credentials("sk-" + "a" * 30), 0, {}, "log_field_kb")

    assert prepared == {"key": "[redacted:openai-key]"}


@dataclass
class _Client:
    url: str
    token: str = field(repr=False)


@dataclass
class _Node:
    name: str
    parent: _Node | None = None


def test_prepare_body_leaves_out_a_dataclass_field_hidden_from_its_repr() -> None:
    prepared = prepare_body(_Client("https://example.com", "hunter2"), 0, {}, "log_field_kb")

    assert prepared == {"url": "https://example.com"}
    assert "token" not in json.dumps(prepared)
    assert "hunter2" not in json.dumps(prepared)


def test_prepare_body_marks_a_dataclass_that_refers_to_itself() -> None:
    node = _Node("a")
    node.parent = node

    prepared = prepare_body(node, 0, {}, "log_field_kb")

    assert prepared == {"name": "a", "parent": "[cycle: _Node]"}


def test_prepare_body_marks_a_dict_that_holds_itself() -> None:
    body: dict[str, object] = {"name": "a"}
    body["self"] = body

    prepared = prepare_body(body, 0, {}, "log_field_kb")

    assert prepared == {"name": "a", "self": "[cycle: dict]"}


def test_prepare_body_marks_a_list_that_holds_itself() -> None:
    items: list[object] = ["a", "b"]
    items.append(items)

    prepared = prepare_body(items, 0, {}, "log_field_kb")

    assert prepared == ["a", "b", "[cycle: list]"]


def test_prepare_body_prepares_the_same_value_twice_side_by_side_in_full() -> None:
    item = {"key": "sk-" + "a" * 30}

    prepared = prepare_body([item, item], 0, {}, "log_field_kb")

    assert prepared == [{"key": "[redacted:openai-key]"}] * 2


def test_prepare_body_turns_a_dataclass_class_into_its_str() -> None:
    prepared = prepare_body(_Credentials, 0, {}, "log_field_kb")

    assert prepared == str(_Credentials)


def test_prepare_body_turns_another_object_into_its_redacted_str() -> None:
    prepared = prepare_body(_Opaque(), 0, {}, "log_field_kb")

    assert prepared == "Opaque([redacted:openai-key])"


@pytest.mark.parametrize("value", [1, 1.5, True, None])
def test_prepare_body_returns_numbers_bools_and_none_unchanged(value: object) -> None:
    prepared = prepare_body(value, 0, {}, "log_field_kb")

    assert prepared is value


_FILLER = 1024 * 1024 - 18


@pytest.mark.parametrize(
    ("body", "attributes", "expected"),
    [
        (
            {"text": "hi"},
            {"orbit.seq": 3},
            PreparedRecord("orbit.event", '{"text": "hi"}', {"orbit.seq": 3}),
        ),
        (
            {"a": "x" * (_FILLER - 1)},
            {"k": "v"},
            PreparedRecord("orbit.event", f'{{"a": "{"x" * (_FILLER - 1)}"}}', {"k": "v"}),
        ),
        (
            {"a": "x" * _FILLER},
            {"k": "v"},
            PreparedRecord(
                RecordName.OVERSIZE,
                "",
                {"k": "v", "orbit.log.name": "orbit.event", "orbit.log.size": LARGEST_RECORD + 1},
            ),
        ),
        (
            {"a": "x" * _FILLER},
            {},
            PreparedRecord("orbit.event", f'{{"a": "{"x" * _FILLER}"}}', {}),
        ),
    ],
)
def test_prepare_record_sends_a_record_up_to_a_megabyte_whole_and_a_larger_one_as_oversize(
    body: object, attributes: Attributes, expected: PreparedRecord
) -> None:
    assert prepare_record("orbit.event", body, attributes, 0, {}) == expected


def test_prepare_record_redacts_and_cuts_the_body_as_prepare_body_does() -> None:
    body = {"key": "collector-key-123", "text": "é" * 100}
    secrets = {"collector-key-123": "otlp-header"}

    record = prepare_record("orbit.event", body, {}, 100, secrets)

    assert record.body == json.dumps(
        prepare_body(body, 100, secrets, "log_field_kb"), ensure_ascii=False
    )
    assert "[redacted:otlp-header]" in record.body
    assert "cut by orbit's log_field_kb" in record.body


def test_prepare_record_sizes_an_attribute_json_cant_hold_by_its_marker_without_raising() -> None:
    attributes = cast(Attributes, {"raw": b"\x00"})

    record = prepare_record("orbit.event", {"b": b"\x00"}, attributes, 0, {})

    assert record == PreparedRecord("orbit.event", '{"b": "[unserialisable: bytes]"}', attributes)


def test_prepare_record_keeps_only_the_id_attributes_of_an_oversize_record() -> None:
    attributes: Attributes = {
        "big": "a" * 2_000_000,
        "orbit.task.id": "task-7",
        "orbit.seq": 3,
        "orbit.ok": True,
        "orbit.share": 0.5,
        "edge": "b" * 256,
        "past": "c" * 257,
        "list": ["x"],
    }

    record = prepare_record("orbit.event", "", attributes, 0, {})

    assert record.name == RecordName.OVERSIZE
    assert record.attributes == {
        "orbit.task.id": "task-7",
        "orbit.seq": 3,
        "orbit.ok": True,
        "orbit.share": 0.5,
        "edge": "b" * 256,
        "orbit.log.name": "orbit.event",
        "orbit.log.size": len(json.dumps(dict(attributes)).encode()) + 2,
    }
    assert len(json.dumps(dict(record.attributes)).encode()) < LARGEST_RECORD
