import pytest

from orbit.wording import (
    CUT_MARK,
    DIFF_CUT_MARK,
    ELLIPSIS,
    MAX_CLOSE_REASON_BYTES,
    MESSAGES_CUT_MARK,
    NO_STEPS_NOTE,
    OUTPUT_CUT_MARK,
    TAIL_CUT_MARK,
    counted,
    cut_to_close_frame,
    join_capped,
    join_ends,
    join_in_words,
    keep_ends,
    keep_head,
    keep_head_and_tail,
    keep_head_bytes,
    keep_tail,
    list_capped,
    noun,
    shorten_commit,
    strip_controls,
    word_error,
    word_gigabytes,
    word_memory_wait,
    word_os_error,
    word_undone,
    word_unfixed,
    word_unlistenable,
    word_unpassed,
)


@pytest.mark.parametrize(
    ("words", "joined"),
    [
        ((), ""),
        (("a",), "a"),
        (("a", "b"), "a and b"),
        (("a", "b", "c"), "a, b and c"),
        (("a", "b", "c", "d"), "a, b, c and d"),
    ],
)
def test_join_in_words_joins_the_last_with_and_and_the_rest_with_commas(
    words: tuple[str, ...], joined: str
) -> None:
    assert join_in_words(words) == joined


@pytest.mark.parametrize(
    ("words", "joined"),
    [
        ((), ""),
        (("a",), "a"),
        (("a", "b"), "a or b"),
        (("a", "b", "c"), "a, b or c"),
    ],
)
def test_join_in_words_with_or_joins_the_last_with_or_and_the_rest_with_commas(
    words: tuple[str, ...], joined: str
) -> None:
    assert join_in_words(words, conjunction="or") == joined


@pytest.mark.parametrize(
    ("items", "joined"),
    [
        ((), ""),
        (("a",), "a"),
        (("a", "b"), "a, b"),
        (("a", "b", "c"), "a, b and 1 more"),
        (("a", "b", "c", "d", "e"), "a, b and 3 more"),
    ],
)
def test_join_capped_joins_up_to_the_limit_with_commas_then_counts_the_rest(
    items: tuple[str, ...], joined: str
) -> None:
    assert join_capped(items, 2) == joined


@pytest.mark.parametrize(
    ("items", "lines"),
    [
        ((), []),
        (("a",), ["a"]),
        (("a", "b"), ["a", "b"]),
        (("a", "b", "c"), ["a", "b", "and 1 more"]),
        (("a", "b", "c", "d", "e"), ["a", "b", "and 3 more"]),
    ],
)
def test_list_capped_lists_up_to_the_limit_then_a_line_counting_the_rest(
    items: tuple[str, ...], lines: list[str]
) -> None:
    assert list_capped(items, 2) == lines


@pytest.mark.parametrize(
    ("sets", "worded"),
    [
        (("stress",), "stress hasn't passed"),
        (("stress", "soak"), "stress and soak haven't passed"),
        (("stress", "soak", "fuzz"), "stress, soak and fuzz haven't passed"),
    ],
)
def test_word_unpassed_agrees_with_one_set_or_several(sets: tuple[str, ...], worded: str) -> None:
    assert word_unpassed(sets) == worded


@pytest.mark.parametrize(
    ("lenses", "worded"),
    [
        (("bugs-reviewer",), "the finding from bugs-reviewer isn't fixed"),
        (("a", "b"), "the findings from a and b aren't fixed"),
        (("a", "b", "c"), "the findings from a, b and c aren't fixed"),
    ],
)
def test_word_unfixed_agrees_with_one_lens_or_several(lenses: tuple[str, ...], worded: str) -> None:
    assert word_unfixed(lenses) == worded


@pytest.mark.parametrize(
    ("sets", "lenses", "worded"),
    [
        (("stress",), (), "stress hasn't passed"),
        (("stress", "soak"), (), "stress and soak haven't passed"),
        ((), ("bugs-reviewer",), "the finding from bugs-reviewer isn't fixed"),
        ((), ("a", "b", "c"), "the findings from a, b and c aren't fixed"),
        (
            ("stress",),
            ("bugs-reviewer",),
            "stress hasn't passed and the finding from bugs-reviewer isn't fixed",
        ),
        (
            ("stress", "soak"),
            ("a", "b", "c"),
            "stress and soak haven't passed and the findings from a, b and c aren't fixed",
        ),
    ],
)
def test_word_undone_joins_the_unpassed_sets_and_the_unfixed_findings_with_and(
    sets: tuple[str, ...], lenses: tuple[str, ...], worded: str
) -> None:
    assert word_undone(sets, lenses) == worded


def test_no_steps_note_says_to_set_steps_up_with_the_planner() -> None:
    assert NO_STEPS_NOTE == "No verification steps — work with the planner to set them up."


@pytest.mark.parametrize(
    ("text", "stripped"),
    [
        ("bad\x1b]52;c;aGk=\x07 news", "bad]52;c;aGk= news"),
        ("\x1b[2K\x1b[1ALanded", "[2K[1ALanded"),
        ("csi\x9b2J and nul\x00 and del\x7f", "csi2J and nul and del"),
        ("next\x85line", "nextline"),
    ],
)
def test_strip_controls_drops_c0_and_c1_control_characters(text: str, stripped: str) -> None:
    assert strip_controls(text) == stripped


def test_strip_controls_turns_line_breaks_and_tabs_into_spaces() -> None:
    assert strip_controls("one\ntwo\r\nthree\tfour\vfive\fsix") == "one two  three four five six"


def test_strip_controls_keeps_printable_unicode() -> None:
    text = "Writing the overview… — ünïcode ✓"
    assert strip_controls(text) == text


@pytest.mark.parametrize(("count", "word"), [(0, "commits"), (1, "commit"), (2, "commits")])
def test_noun_is_singular_only_for_one(count: int, word: str) -> None:
    assert noun(count, "commit") == word


@pytest.mark.parametrize(("count", "word"), [(0, "stashes"), (1, "stash"), (2, "stashes")])
def test_noun_takes_an_irregular_plural(count: int, word: str) -> None:
    assert noun(count, "stash", "stashes") == word


@pytest.mark.parametrize(("count", "text"), [(0, "0 commits"), (1, "1 commit"), (2, "2 commits")])
def test_counted_puts_the_count_before_a_noun_singular_only_for_one(count: int, text: str) -> None:
    assert counted(count, "commit") == text


@pytest.mark.parametrize(("count", "text"), [(0, "0 stashes"), (1, "1 stash"), (2, "2 stashes")])
def test_counted_takes_an_irregular_plural(count: int, text: str) -> None:
    assert counted(count, "stash", "stashes") == text


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (1_200_000_000, "1.2 GB"),
        (2_000_000_000, "2 GB"),
        (1_960_000_000, "2 GB"),
        (0, "0 GB"),
        (12_340_000_000, "12.3 GB"),
    ],
)
def test_memory_is_worded_in_gb_to_one_decimal_dropping_a_zero(count: int, text: str) -> None:
    assert word_gigabytes(count) == text


def test_a_wait_for_memory_says_how_much_is_free_and_needed() -> None:
    assert (
        word_memory_wait(1_200_000_000, 2_000_000_000)
        == "waiting for memory: 1.2 GB free, needs 2 GB"
    )


def test_a_full_commit_is_shortened_to_its_first_seven_characters() -> None:
    assert shorten_commit("0123456789abcdef0123456789abcdef01234567") == "0123456"


@pytest.mark.parametrize("commit", ["0123456", "abc", ""])
def test_a_commit_seven_characters_or_shorter_comes_back_unchanged(commit: str) -> None:
    assert shorten_commit(commit) == commit


@pytest.mark.parametrize(
    ("text", "limit", "marker", "kept"),
    [
        ("abcd", 5, "…", "abcd"),
        ("abcde", 5, "…", "abcde"),
        ("abcdef", 5, "…", "abcd…"),
        ("abcdef", 5, "", "abcde"),
        ("abcdef", 2, "-cut-", "-c"),
        ("abcdef", 0, "…", ""),
    ],
)
def test_keeping_the_head_cuts_text_past_the_limit_to_its_start_and_the_marker(
    text: str, limit: int, marker: str, kept: str
) -> None:
    assert keep_head(text, limit, marker) == kept


@pytest.mark.parametrize(
    ("text", "limit", "marker", "kept"),
    [
        ("abcd", 5, "…", "abcd"),
        ("abcde", 5, "…", "abcde"),
        ("abcdef", 5, "…", "ab…"),
        ("abcdef", 5, "", "abcde"),
        ("abcdef", 2, "-cut-", "-c"),
        ("abcdef", 2, "…", ""),
        ("abcdef", 0, "…", ""),
        ("aéé", 4, "", "aé"),
        ("aéé", 3, "-", "a-"),
        ("a€€", 6, "", "a€"),
        ("a€€", 5, "", "a€"),
        ("a😀😀", 8, "", "a😀"),
        ("a😀😀", 7, "-", "a😀-"),
        ("a😀😀", 5, "-", "a-"),
    ],
)
def test_keeping_the_head_bytes_cuts_text_past_the_limit_between_characters(
    text: str, limit: int, marker: str, kept: str
) -> None:
    assert keep_head_bytes(text, limit, marker) == kept
    assert len(kept.encode()) <= limit


def test_a_close_reason_within_the_close_frames_limit_is_kept_whole() -> None:
    reason = "x" * MAX_CLOSE_REASON_BYTES
    assert cut_to_close_frame(reason) == reason


def test_a_long_close_reason_is_cut_to_the_close_frames_limit_ending_in_an_ellipsis() -> None:
    reason = cut_to_close_frame("x" * 300)
    assert len(reason.encode()) == MAX_CLOSE_REASON_BYTES == 123
    assert reason == "x" * 120 + ELLIPSIS


def test_cutting_to_a_close_frame_never_splits_a_character() -> None:
    reason = cut_to_close_frame("é" * 100)
    assert len(reason.encode()) <= MAX_CLOSE_REASON_BYTES
    assert reason == "é" * 60 + ELLIPSIS


@pytest.mark.parametrize(
    ("text", "limit", "marker", "kept"),
    [
        ("abcd", 5, "… ", "abcd"),
        ("abcde", 5, "… ", "abcde"),
        ("abcdef", 5, "… ", "… def"),
        ("abcdef", 5, "", "bcdef"),
        ("abcdef", 2, "-cut-", "-c"),
        ("abcdef", 0, "…", ""),
    ],
)
def test_keeping_the_tail_cuts_text_past_the_limit_to_the_marker_and_its_end(
    text: str, limit: int, marker: str, kept: str
) -> None:
    assert keep_tail(text, limit, marker) == kept


@pytest.mark.parametrize("text", ["", "abcde", "abcdef"])
def test_keeping_the_head_and_tail_returns_text_within_both_whole(text: str) -> None:
    assert keep_head_and_tail(text, 2, 4, "[cut]") == text


def test_keeping_the_head_and_tail_cuts_longer_text_to_both_around_the_marker() -> None:
    assert keep_head_and_tail("abcdefghij", 2, 4, "[cut]") == "ab[cut]ghij"


def test_keeping_no_tail_keeps_only_the_head_and_the_marker() -> None:
    assert keep_head_and_tail("abcdefg", 3, 0, "…") == "abc…"


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (0, "0 bytes"),
        (1023, "1023 bytes"),
        (1024, "1 KB"),
        (1535, "1 KB"),
        (1537, "2 KB"),
        (1024 * 1024 - 1, "1024 KB"),
        (1024 * 1024, "1 MB"),
        (int(2.4 * 1024 * 1024), "2 MB"),
        (int(2.6 * 1024 * 1024), "3 MB"),
    ],
)
def test_the_cut_marker_words_its_size_whole_in_bytes_and_1024_byte_kb_or_mb(
    count: int, text: str
) -> None:
    assert join_ends(b"a", count, b"z", "x_kb") == f"a\n… {text} cut by orbit's x_kb …\nz"


@pytest.mark.parametrize(
    ("text", "limit", "kept"),
    [
        ("abcd", 6, "abcd"),
        ("abcdef", 6, "abcdef"),
        ("abcdefg", 6, "abc\n… 1 bytes cut by orbit's x_kb …\nefg"),
        ("abcdefgh", 5, "ab\n… 4 bytes cut by orbit's x_kb …\ngh"),
        ("aébcdefgh", 4, "a\n… 6 bytes cut by orbit's x_kb …\ngh"),
        ("abcdefgé", 2, "a\n… 7 bytes cut by orbit's x_kb …\n"),
        ("é", 0, "\n… 2 bytes cut by orbit's x_kb …\n"),
        ("a" * 4096, 2048, f"{'a' * 1024}\n… 2 KB cut by orbit's x_kb …\n{'a' * 1024}"),
    ],
)
def test_keeping_the_ends_cuts_text_past_the_byte_limit_to_its_halves_around_the_marker(
    text: str, limit: int, kept: str
) -> None:
    assert keep_ends(text, limit, "x_kb") == kept


def test_joining_the_ends_drops_a_character_split_at_either_end() -> None:
    encoded = "éaé".encode()
    assert (
        join_ends(encoded[1:3], 7, encoded[:-1], "x_kb") == "a\n… 7 bytes cut by orbit's x_kb …\néa"
    )


def test_cut_mark_is_a_line_saying_the_text_was_cut() -> None:
    assert CUT_MARK == "\n[… cut]"


def test_ellipsis_is_the_one_character_cut_mark() -> None:
    assert ELLIPSIS == "…"


def test_tail_cut_mark_is_the_ellipsis_and_a_space() -> None:
    assert TAIL_CUT_MARK == "… "


def test_trimmed_marks_are_a_line_naming_what_was_trimmed() -> None:
    assert (DIFF_CUT_MARK, MESSAGES_CUT_MARK) == ("\n… (diff trimmed)", "\n… (messages trimmed)")


def test_output_cut_mark_is_a_paragraph_saying_the_output_was_cut() -> None:
    assert OUTPUT_CUT_MARK == "\n\n[… output cut …]\n\n"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (OSError(13, "Permission denied", "/etc/shadow"), "Permission denied"),
        (OSError("the disk went away"), "the disk went away"),
    ],
)
def test_an_os_error_is_worded_by_its_reason_else_its_message(error: OSError, reason: str) -> None:
    assert word_os_error(error) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (PermissionError(13, "Permission denied", "/etc/shadow"), "Permission denied"),
        (
            ValueError("Separator is found, but chunk is longer than limit"),
            "Separator is found, but chunk is longer than limit",
        ),
    ],
)
def test_an_os_error_is_worded_by_its_reason_and_any_other_error_by_its_message(
    error: Exception, reason: str
) -> None:
    assert word_error(error) == reason


@pytest.mark.parametrize(
    ("where", "error", "worded"),
    [
        (
            "127.0.0.1:8433",
            OSError(98, "Address already in use"),
            "Can't listen on 127.0.0.1:8433: Address already in use",
        ),
        ("/run/orbit.sock", OSError("no room"), "Can't listen on /run/orbit.sock: no room"),
    ],
)
def test_an_unlistenable_address_is_worded_with_where_and_why(
    where: str, error: OSError, worded: str
) -> None:
    assert word_unlistenable(where, error) == worded
