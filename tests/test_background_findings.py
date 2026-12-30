import pytest
from hypothesis import given
from hypothesis import strategies as st

from orbit.agent.domain.background_findings import (
    MAX_FINDING_BYTES,
    MAX_FINDING_FILES,
    MAX_FINDING_KEY_CHARACTERS,
    FindingFile,
    FindingsExtent,
    FindingsRead,
    PendingReport,
    choose_finding_names,
    choose_report,
    collect_findings,
    find_skipped_notice,
    is_temporary_name,
    parse_finding,
    parse_finding_key,
    parse_named_finding,
    word_findings_report,
    word_findings_skipped,
)
from orbit.agent.domain.verification import MAX_OUTPUT_CHARACTERS

LONGEST_KEY = "k" * 64

KEY_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")

_KEYS = st.from_regex(r"[a-z0-9-]{1,64}", fullmatch=True)

_NAMES = st.one_of(
    _KEYS.map(lambda key: f"{key}.md"),
    _KEYS,
    st.sampled_from([0, 1, 64, 65]).map(lambda size: f"{'k' * size}.md"),
    st.builds(
        lambda key, place, wrong: f"{key[:place]}{wrong}{key[place:]}.md",
        _KEYS,
        st.integers(0, 64),
        st.sampled_from("AZ_./ é\n"),
    ),
    st.text(max_size=70),
)

_FINDING_BYTES = st.one_of(
    st.binary(max_size=64),
    st.text(max_size=64).map(str.encode),
    st.integers(MAX_FINDING_BYTES - 1, MAX_FINDING_BYTES + 1).map(lambda size: b"T" * size),
)


def is_finding_name(name: str) -> bool:
    key = name[: -len(".md")]
    return name.endswith(".md") and 1 <= len(key) <= 64 and set(key) <= KEY_CHARACTERS


def is_titled_utf8(data: bytes) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return text.split("\n", 1)[0].strip() != ""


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


@given(_NAMES)
def test_a_name_gives_its_key_exactly_when_it_is_a_short_lowercase_key_and_md(name: str) -> None:
    key = parse_finding_key(name)

    assert key == (name.removesuffix(".md") if is_finding_name(name) else None)


@pytest.mark.parametrize(("name", "temporary"), [(".a.md.tmp", True), ("a.md", False)])
def test_a_name_starting_with_a_dot_is_temporary(name: str, temporary: bool) -> None:
    assert is_temporary_name(name) is temporary


@pytest.mark.parametrize(
    "data",
    [b"x" * (MAX_FINDING_BYTES + 1), b"Title\n\xff\xfe", b"  \nbody", b"", b"\t\r\nbody"],
)
def test_an_oversized_undecodable_or_untitled_finding_is_refused(data: bytes) -> None:
    assert parse_finding("a", data) is None


@given(_FINDING_BYTES)
def test_any_bytes_are_read_as_a_finding_exactly_when_titled_utf8_within_the_limit(
    data: bytes,
) -> None:
    finding = parse_finding("a", data)

    accepted = len(data) <= MAX_FINDING_BYTES and is_titled_utf8(data)
    assert (finding is not None) is accepted
    assert finding is None or (finding.text.encode() == data and finding.title != "")


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("a.md", b"Title\nbody", FindingFile("a", "Title", "Title\nbody")),
        ("a.txt", b"Title\nbody", None),
        ("A.md", b"Title\nbody", None),
        ("a", b"Title\nbody", None),
        ("a.md", b"  \nbody", None),
        ("a.md", b"T" * (MAX_FINDING_BYTES + 1), None),
    ],
)
def test_a_named_finding_is_its_bytes_parsed_under_the_key_its_name_gives(
    name: str, data: bytes, expected: FindingFile | None
) -> None:
    assert parse_named_finding(name, data) == expected


@given(_NAMES, _FINDING_BYTES)
def test_a_name_without_a_key_gives_no_finding_whatever_the_bytes(name: str, data: bytes) -> None:
    finding = parse_named_finding(name, data)

    assert finding is None or parse_finding_key(name) == finding.key


def find_finding_names(contents: dict[str, bytes]) -> set[str]:
    return {name for name, data in contents.items() if parse_named_finding(name, data) is not None}


def find_skipped(contents: dict[str, bytes], found: set[str]) -> set[str]:
    return {name for name in contents if not is_temporary_name(name) and name not in found}


@given(st.dictionaries(_NAMES, _FINDING_BYTES, max_size=6))
def test_any_named_bytes_collect_as_the_findings_by_key_and_the_other_untemporary_names_skipped(
    contents: dict[str, bytes],
) -> None:
    chosen = choose_finding_names(contents)

    read = collect_findings(
        ((name, parse_named_finding(name, contents[name])) for name in chosen.names), chosen.extent
    )

    found = find_finding_names(contents)
    assert [each.key for each in read.findings] == sorted(name[:-3] for name in found)
    assert all(each.text.encode() == contents[f"{each.key}.md"] for each in read.findings)
    assert set(read.skipped) == find_skipped(contents, found)
    assert read.extent == "whole"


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


def test_the_skipped_notice_names_the_key_length_limit() -> None:
    worded = word_findings_skipped("fuzz", ["a.txt"])

    assert f"dashes, at most {MAX_FINDING_KEY_CHARACTERS})" in worded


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


def _finding(key: str, length: int = 10) -> FindingFile:
    return FindingFile(key, key.title(), "x" * length)


def _read(*keys: str) -> FindingsRead:
    return FindingsRead(tuple(_finding(key) for key in keys), (), "whole")


@pytest.mark.parametrize(
    ("read", "reported", "report"),
    [
        (_read("c", "a", "b"), set(), PendingReport((_finding("a"), _finding("b")), frozenset())),
        (_read("a", "b"), {"a"}, PendingReport((_finding("b"),), frozenset())),
        (_read("b"), {"a", "c"}, PendingReport((_finding("b"),), frozenset({"a", "c"}))),
        (
            FindingsRead((_finding("b"),), (), "cut"),
            {"a", "c"},
            PendingReport((_finding("b"),), frozenset()),
        ),
        (_read("a"), {"a"}, PendingReport((), frozenset())),
        (_read(), set(), PendingReport((), frozenset())),
    ],
)
def test_a_report_holds_the_first_unreported_findings_by_key_and_the_reported_keys_gone(
    read: FindingsRead, reported: set[str], report: PendingReport
) -> None:
    assert choose_report("fuzz", read, frozenset(reported), 2) == report


_REPORT_KEYS = st.text(st.sampled_from("abcdef"), min_size=1, max_size=2)


@given(
    lengths=st.dictionaries(_REPORT_KEYS, st.integers(0, MAX_FINDING_BYTES), max_size=8),
    reported=st.frozensets(_REPORT_KEYS, max_size=8),
    extent=st.sampled_from(["whole", "cut"]),
    limit=st.integers(min_value=1, max_value=10),
)
def test_a_report_holds_a_nonempty_key_ordered_prefix_of_the_unreported_and_the_whole_reads_gone(
    lengths: dict[str, int], reported: frozenset[str], extent: FindingsExtent, limit: int
) -> None:
    findings = tuple(_finding(key, length) for key, length in lengths.items())
    unreported = sorted(
        (each for each in findings if each.key not in reported), key=lambda each: each.key
    )
    gone = reported - set(lengths) if extent == "whole" else frozenset()

    report = choose_report("fuzz", FindingsRead(findings, (), extent), reported, limit)

    assert report.new == tuple(unreported[: len(report.new)])
    assert bool(report.new) == bool(unreported)
    assert reported.isdisjoint(each.key for each in report.new)
    assert len(report.new) <= limit
    assert report.gone == gone
    assert report.gone.isdisjoint(lengths)


def _choose_new(*findings: FindingFile) -> tuple[FindingFile, ...]:
    return choose_report("fuzz", FindingsRead(findings, (), "whole"), frozenset(), 10).new


@pytest.mark.parametrize(
    ("lengths", "count"),
    [
        ((3000, 3000, 3000), 2),
        ((MAX_FINDING_BYTES // 2, MAX_FINDING_BYTES // 2), 1),
        ((MAX_FINDING_BYTES, 10), 1),
        ((MAX_FINDING_BYTES,), 1),
    ],
)
def test_a_report_holds_only_the_whole_findings_that_fit_the_output_and_at_least_one(
    lengths: tuple[int, ...], count: int
) -> None:
    findings = tuple(_finding(f"k{index}", length) for index, length in enumerate(lengths))

    new = _choose_new(*findings)

    assert new == findings[:count]


@pytest.mark.parametrize(("over", "count"), [(0, 2), (1, 1)])
def test_a_worded_report_fits_the_output_limit_to_the_character(over: int, count: int) -> None:
    spare = MAX_OUTPUT_CHARACTERS - len(
        word_findings_report("fuzz", (_finding("a", 0), _finding("b", 0)))
    )
    findings = (_finding("a", spare // 2), _finding("b", spare - spare // 2 + over), _finding("c"))

    new = _choose_new(*findings)

    assert new == findings[:count]
    assert len(word_findings_report("fuzz", new)) <= MAX_OUTPUT_CHARACTERS


def test_a_findings_report_counts_them_and_gives_each_title_key_and_whole_text() -> None:
    findings = (
        FindingFile("null-deref", "Null deref\x1b[2J", "Null deref\nin parse\n"),
        FindingFile("overflow", "Overflow", "Overflow"),
    )

    assert word_findings_report("fuzz", findings) == (
        "fuzz found 2 new problems.\n\n"
        "### Null deref[2J\nFinding null-deref.\n\nNull deref\nin parse\n\n\n"
        "### Overflow\nFinding overflow.\n\nOverflow"
    )


def test_a_findings_report_of_one_says_one_new_problem() -> None:
    report = word_findings_report("fuzz", (FindingFile("a", "A", "A"),))

    assert report.startswith("fuzz found 1 new problem.\n\n")
