import pytest

from orbit.agent.domain.background_findings import (
    MAX_FINDING_BYTES,
    MAX_FINDING_FILES,
    FindingFile,
    FindingsRead,
    choose_finding_names,
    collect_findings,
    find_skipped_notice,
    is_temporary_name,
    parse_finding,
    parse_finding_key,
    word_findings_skipped,
)

LONGEST_KEY = "k" * 64


@pytest.mark.parametrize(
    ("name", "key"),
    [("a.md", "a"), ("null-deref-3.md", "null-deref-3"), (f"{LONGEST_KEY}.md", LONGEST_KEY)],
)
def test_a_name_of_a_short_lowercase_key_and_md_gives_the_key(name: str, key: str) -> None:
    assert parse_finding_key(name) == key


@pytest.mark.parametrize(
    "name",
    [f"{LONGEST_KEY}k.md", "A.md", "a_b.md", "a.txt", ".md", "a.md.tmp", "../a.md", "a", "a\n.md"],
)
def test_a_name_outside_the_contract_gives_no_key(name: str) -> None:
    assert parse_finding_key(name) is None


@pytest.mark.parametrize(("name", "temporary"), [(".a.md.tmp", True), ("a.md", False)])
def test_a_name_starting_with_a_dot_is_temporary(name: str, temporary: bool) -> None:
    assert is_temporary_name(name) is temporary


@pytest.mark.parametrize(
    "data",
    [b"x" * (MAX_FINDING_BYTES + 1), b"Title\n\xff\xfe", b"  \nbody", b"", b"\t\r\nbody"],
)
def test_an_oversized_undecodable_or_untitled_finding_is_refused(data: bytes) -> None:
    assert parse_finding("a", data) is None


def test_a_finding_of_exactly_the_limit_is_read() -> None:
    data = b"T" * MAX_FINDING_BYTES

    assert parse_finding("a", data) == FindingFile("a", "T" * MAX_FINDING_BYTES, data.decode())


def test_a_findings_title_is_its_stripped_first_line_and_its_text_the_whole_file() -> None:
    text = "  Null deref in parse  \r\nStack:\n  at parse\n"

    assert parse_finding("null", text.encode()) == FindingFile("null", "Null deref in parse", text)


def test_temporary_names_arent_candidates_and_the_rest_are_sorted() -> None:
    chosen = choose_finding_names(["b.md", ".c.md.tmp", "a.txt", "a.md"])

    assert (chosen.names, chosen.extent) == (("a.md", "a.txt", "b.md"), "whole")


def test_more_candidates_than_the_limit_are_cut_to_the_first_by_name() -> None:
    names = [f"f{number:03}.md" for number in range(MAX_FINDING_FILES + 1)]

    chosen = choose_finding_names(reversed(names))

    assert (chosen.names, chosen.extent) == (tuple(names[:MAX_FINDING_FILES]), "cut")


def test_exactly_the_limit_of_candidates_is_whole() -> None:
    names = [f"f{number:03}.md" for number in range(MAX_FINDING_FILES)]

    assert choose_finding_names(names).extent == "whole"


def test_collected_findings_are_ordered_by_key_and_the_unread_names_skipped() -> None:
    b, a = FindingFile("b", "B", "B"), FindingFile("a", "A", "A")

    collected = collect_findings([("b.md", b), ("z.txt", None), ("a.md", a), ("sub", None)], "cut")

    assert collected == FindingsRead((a, b), ("sub", "z.txt"), "cut")


def test_the_skipped_notice_names_the_files_and_the_contract() -> None:
    assert word_findings_skipped("fuzz", ["a.txt", "sub", "BIG.md"]) == (
        "Background test fuzz wrote files Orbit skipped in its findings folder: a.txt, sub, BIG.md."
        " Each finding is one plain file named <key>.md (lowercase letters, digits and dashes,"
        " at most 64), at most 8 KB, starting with its title."
    )


def test_the_skipped_notice_lists_ten_names_and_counts_the_rest() -> None:
    names = [f"n{number:02}" for number in range(13)]

    worded = word_findings_skipped("fuzz", names)

    assert "n00, n01, n02, n03, n04, n05, n06, n07, n08, n09 and 3 more." in worded
    assert "n10" not in worded


def test_the_skipped_notice_strips_control_characters_from_names() -> None:
    worded = word_findings_skipped("fuzz", ["a\x1b[2J\nb"])

    assert "\x1b" not in worded
    assert "\n" not in worded


@pytest.mark.parametrize(
    ("skipped", "last_noted", "noticed"),
    [
        (("a.txt",), (), True),
        (("a.txt",), ("a.txt",), False),
        (("a.txt", "b.txt"), ("a.txt",), True),
        ((), ("a.txt",), False),
        ((), (), False),
    ],
)
def test_skipped_names_are_noticed_only_when_they_differ_from_those_last_noted(
    skipped: tuple[str, ...], last_noted: tuple[str, ...], noticed: bool
) -> None:
    notice = find_skipped_notice("fuzz", skipped, last_noted)

    assert notice == (word_findings_skipped("fuzz", skipped) if noticed else None)
