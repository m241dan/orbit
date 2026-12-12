"""The rules of attaching files with ``@path`` in the TUI's prompt: the tokens, which attach a
file, the line above the prompt, the text sent, what a sent message shows and the path tab
completes, and the controller completing it."""

import pytest

from orbit.protocol import PLANNER
from orbit.tui.view.attaching import (
    AtToken,
    AtWord,
    LocalFile,
    PathCompleter,
    complete_at_word,
    find_at_tokens,
    find_at_word,
    find_word_folder,
    pick_attached,
    strip_attached,
    word_attached_line,
    word_sent,
)
from orbit.tui.view.explorer import Completion
from tests.local_files_fakes import FakePrompt, MemoryFiles, TypingFolders

MB = 1_000_000


def attached(text: str, sizes: dict[str, int | None]) -> tuple[LocalFile, ...]:
    """The files ``text``'s tokens attach, given each path's ``sizes``."""
    return pick_attached(find_at_tokens(text), sizes)


def file(name: str, size: int) -> LocalFile:
    """The file ``name`` of ``size`` bytes, attached by a token naming it alone."""
    return LocalFile(AtToken(0, len(name) + 1, name), name, size)


def test_a_bare_token_runs_to_whitespace() -> None:
    assert find_at_tokens("Plan this @docs/spec.md please") == (AtToken(10, 23, "docs/spec.md"),)


def test_a_quoted_token_takes_its_spaces() -> None:
    assert find_at_tokens('read @"my spec.md" now') == (AtToken(5, 18, "my spec.md"),)


def test_an_at_inside_a_word_is_no_token() -> None:
    assert find_at_tokens("mail me@example.com") == ()


def test_a_token_naming_a_file_attaches_it_and_leaves_the_text() -> None:
    text = "Plan this @docs/spec.md please"
    files = attached(text, {"docs/spec.md": 12_000})
    assert [(each.name, each.size) for each in files] == [("spec.md", 12_000)]
    assert strip_attached(text, files) == "Plan this please"


def test_a_token_naming_no_file_stays_text() -> None:
    text = "ask @planner"
    files = attached(text, {"planner": None})
    assert files == ()
    assert strip_attached(text, files) == "ask @planner"


def test_a_quoted_path_attaches_the_file_its_quotes_name() -> None:
    text = 'see @"my spec.md"'
    files = attached(text, {"my spec.md": 3})
    assert [each.name for each in files] == ["my spec.md"]
    assert strip_attached(text, files) == "see"


def test_a_home_path_attaches_by_its_last_part() -> None:
    files = attached("@~/x.md", {"~/x.md": 3})
    assert [each.name for each in files] == ["x.md"]


def test_stripping_tokens_keeps_the_lines_and_the_other_spaces() -> None:
    text = "@a.md first  line\nsecond @b.md line"
    files = attached(text, {"a.md": 1, "b.md": 1})
    assert strip_attached(text, files) == "first  line\nsecond line"


def test_the_line_names_each_file_and_its_size() -> None:
    files = (file("spec.md", 12_000), file("notes.txt", 1_000))
    assert word_attached_line(files, PLANNER) == "spec.md · 12 KB  notes.txt · 1 KB"


def test_the_line_says_why_a_file_too_big_cant_be_sent() -> None:
    assert word_attached_line((file("big.md", 6 * MB),), PLANNER) == "big.md: over 5 MB"


def test_the_line_says_only_the_planner_takes_files() -> None:
    assert word_attached_line((file("spec.md", 1),), "architect") == (
        "Architect can't take attachments; only the planner reads them."
    )


def test_the_line_hides_without_files() -> None:
    assert word_attached_line((), "architect") is None


def test_a_sent_message_shows_a_line_per_file_under_its_text() -> None:
    assert word_sent("Plan this", [("spec.md", 12_000)]) == "Plan this\n\n📎 spec.md · 12 KB"


def test_a_message_of_only_files_shows_just_their_lines() -> None:
    assert word_sent("", [("a.md", 1), ("b.png", 2_000)]) == "📎 a.md · 1 B\n\n📎 b.png · 2 KB"


@pytest.mark.parametrize(
    ("before", "word"),
    [
        ("see @do", AtWord(4, "do", "bare")),
        ("@", AtWord(0, "", "bare")),
        ('see @"my sp', AtWord(4, "my sp", "quoted")),
        ("line\n@docs/sp", AtWord(5, "docs/sp", "bare")),
        ("see @do ", None),
        ("me@do", None),
        ('see @"done"', None),
    ],
)
def test_tab_completes_the_path_after_an_at_the_cursor_ends(
    before: str, word: AtWord | None
) -> None:
    assert find_at_word(before) == word


def test_the_folder_completed_is_before_the_last_slash() -> None:
    assert find_word_folder(AtWord(0, "docs/sp", "bare")) == "docs"
    assert find_word_folder(AtWord(0, "do", "bare")) == ""


def test_several_matches_are_candidates() -> None:
    names = ("done.md", "docs/", "README.md")
    assert complete_at_word(AtWord(0, "do", "bare"), names) == Completion(
        "@do", ("docs/", "done.md")
    )


def test_one_folder_matching_completes_with_its_slash() -> None:
    names = ("done.md", "docs/")
    assert complete_at_word(AtWord(0, "doc", "bare"), names) == Completion("@docs/")


def test_one_file_matching_completes_without_a_slash() -> None:
    word = AtWord(0, "docs/sp", "bare")
    assert complete_at_word(word, ("spec.md", "notes.txt")) == Completion("@docs/spec.md")


def test_several_matches_complete_their_shared_prefix() -> None:
    names = ("spec-a.md", "spec-b.md")
    assert complete_at_word(AtWord(0, "s", "bare"), names) == Completion("@spec-", names)


def test_nothing_matching_completes_nothing() -> None:
    assert complete_at_word(AtWord(0, "x", "bare"), ("spec.md",)) is None


def test_hidden_entries_match_only_a_dot() -> None:
    names = (".git/", "src/")
    assert complete_at_word(AtWord(0, "", "bare"), names) == Completion("@src/")
    assert complete_at_word(AtWord(0, ".", "bare"), names) == Completion("@.git/")


def test_a_name_with_a_space_completes_in_quotes() -> None:
    assert complete_at_word(AtWord(0, "my", "bare"), ("my spec.md",)) == Completion('@"my spec.md"')


def test_a_quoted_folder_completes_open() -> None:
    assert complete_at_word(AtWord(0, "my", "quoted"), ("my docs/",)) == Completion('@"my docs/')


def test_quoted_candidates_stay_open() -> None:
    names = ("my a.md", "my b.md")
    assert complete_at_word(AtWord(0, "m", "quoted"), names) == Completion('@"my ', names)


def docs_folders[Files: MemoryFiles](files: Files) -> Files:
    """``files``, holding the folder ``docs/`` with ``spec.md``, and ``done.md``."""
    files.folders = {"": ("docs/", "done.md"), "docs": ("spec.md",)}
    return files


async def test_the_completer_puts_the_one_match_in_place() -> None:
    prompt = FakePrompt("see @docs/s and more", cursor=11)
    await PathCompleter(docs_folders(MemoryFiles()), prompt).complete()
    assert prompt.text == "see @docs/spec.md and more"
    assert prompt.cursor == 17
    assert prompt.candidates == []


async def test_the_completer_shows_several_candidates() -> None:
    prompt = FakePrompt("@do")
    await PathCompleter(docs_folders(MemoryFiles()), prompt).complete()
    assert prompt.text == "@do"
    assert prompt.candidates == ["docs/  done.md"]


async def test_the_completer_matching_nothing_leaves_the_text() -> None:
    prompt = FakePrompt("@x")
    await PathCompleter(docs_folders(MemoryFiles()), prompt).complete()
    assert prompt.text == "@x"
    assert prompt.candidates == []


async def test_the_completer_changes_nothing_when_typed_on_while_listing() -> None:
    prompt = FakePrompt("@do")
    await PathCompleter(docs_folders(TypingFolders(prompt, "c")), prompt).complete()
    assert prompt.text == "@doc"
    assert prompt.candidates == []


async def test_editing_after_candidates_hides_them_once() -> None:
    prompt = FakePrompt("@do")
    completer = PathCompleter(docs_folders(MemoryFiles()), prompt)
    await completer.complete()
    completer.edited("@do")
    assert prompt.candidates == ["docs/  done.md"]
    completer.edited("@don")
    completer.edited("@done")
    assert prompt.candidates == ["docs/  done.md", None]


async def test_the_completer_completes_only_after_an_at() -> None:
    prompt = FakePrompt("see do")
    completer = PathCompleter(docs_folders(MemoryFiles()), prompt)
    assert not completer.can_complete()
    await completer.complete()
    assert prompt.text == "see do"
    assert PathCompleter(MemoryFiles(), FakePrompt("see @do")).can_complete()
