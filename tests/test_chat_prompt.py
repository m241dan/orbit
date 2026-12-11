from textual import events, on
from textual.app import App, ComposeResult
from textual.pilot import Pilot
from textual.widgets.text_area import Location

from orbit.tui.widgets import ChatPrompt
from tests.local_files_fakes import MemoryFiles

WIDTH = 40  # 36 columns of text inside the border and padding.


class ChatApp(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[str] = []

    def compose(self) -> ComposeResult:
        yield ChatPrompt(placeholder="Press i to type", id="prompt", files=MemoryFiles())

    @on(ChatPrompt.Submitted)
    def _sent(self, message: ChatPrompt.Submitted) -> None:
        self.sent.append(message.text)
        message.prompt.clear()


class FilesApp(ChatApp):
    """A prompt completing paths from ``files``, recording the candidates it shows."""

    def __init__(self, files: MemoryFiles) -> None:
        super().__init__()
        self.files = files
        self.candidates: list[str | None] = []

    def compose(self) -> ComposeResult:
        yield ChatPrompt(id="prompt", files=self.files, show_candidates=self.candidates.append)


class TypingFiles(MemoryFiles):
    """Files whose listing takes long enough for the user to type ``typed`` in ``prompt``."""

    def __init__(self, typed: str) -> None:
        super().__init__()
        self.typed = typed
        self.prompt: ChatPrompt | None = None

    async def list_names(self, folder: str) -> tuple[str, ...]:
        assert self.prompt is not None
        self.prompt.insert(self.typed)
        return await super().list_names(folder)


def holding_docs[Files: MemoryFiles](files: Files) -> Files:
    """``files``, holding the folder ``docs/`` with ``spec.md``, and ``done.md``."""
    files.folders = {"": ("docs/", "done.md"), "docs": ("spec.md",)}
    return files


async def typed_and_tabbed(app: FilesApp, pilot: Pilot[None], text: str) -> ChatPrompt:
    """The prompt, once ``text`` was typed in it and tab pressed."""
    prompt = app.query_one(ChatPrompt)
    prompt.enter_insert_mode()
    prompt.insert(text)
    await pilot.press("tab")
    await pilot.pause()
    return prompt


def rows(prompt: ChatPrompt) -> int:
    """The rows of text the prompt shows, inside its border."""
    return prompt.region.height - 2


async def delete_back_to(pilot: Pilot[None], prompt: ChatPrompt, end: Location) -> int:
    """The prompt's rows after cutting its text back to ``end`` directly, before deleting one
    more character by pressing backspace, as the user would."""
    prompt.delete(end, prompt.document.end)
    prompt.move_cursor(end)
    await pilot.pause()
    cut = rows(prompt)
    await pilot.press("backspace")
    await pilot.pause()
    return cut


async def test_starts_one_row_high_in_normal_mode() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        assert rows(prompt) == 1
        await pilot.press(*"hi")
        assert prompt.text == ""
        assert app.focused is None


async def test_a_long_line_wraps_and_grows_the_box() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        prompt.insert("word " * 12)
        await pilot.pause()
        assert "\n" not in prompt.text
        assert rows(prompt) == 2


async def test_grows_up_to_eight_rows_then_scrolls() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        prompt.insert("word " * 50)
        await pilot.pause()
        assert rows(prompt) == 8
        assert prompt.max_scroll_y > 0


async def test_pasted_newlines_are_kept_and_grow_the_box() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        await pilot.pause()
        app.post_message(events.Paste("one\ntwo\nthree"))
        await pilot.pause()
        assert prompt.text == "one\ntwo\nthree"
        assert rows(prompt) == 3


async def test_enter_sends_the_whole_text_then_clears_and_shrinks() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        app.post_message(events.Paste("one\ntwo"))
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert app.sent == ["one\ntwo"]
        assert prompt.text == ""
        assert rows(prompt) == 1


async def test_escape_keeps_the_draft_and_returns_to_normal_mode() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        await pilot.press("a", "escape", "b")
        assert app.focused is None
        assert prompt.text == "a"
        assert app.sent == []
        prompt.enter_insert_mode()
        await pilot.press("b")
        assert prompt.text == "ab"


async def test_insert_mode_does_nothing_while_disabled() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.disabled = True
        prompt.enter_insert_mode()
        await pilot.pause()
        assert app.focused is None


async def test_shrinks_as_wrapped_text_is_deleted() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        prompt.insert("word " * 50)
        await pilot.pause()
        assert rows(prompt) == 8
        assert await delete_back_to(pilot, prompt, (0, 71)) == 3
        assert rows(prompt) == 2
        await delete_back_to(pilot, prompt, (0, 6))
        assert prompt.text == "word "
        assert rows(prompt) == 1
        assert prompt.max_scroll_y == 0


async def test_shrinks_as_pasted_lines_are_deleted() -> None:
    app = ChatApp()
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = app.query_one(ChatPrompt)
        prompt.enter_insert_mode()
        await pilot.pause()
        app.post_message(events.Paste("one\ntwo\nthree"))
        await pilot.pause()
        assert rows(prompt) == 3
        await delete_back_to(pilot, prompt, (1, 0))
        assert prompt.text == "one"
        assert rows(prompt) == 1


async def test_tab_after_an_at_completes_the_path_typed() -> None:
    app = FilesApp(holding_docs(MemoryFiles()))
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = await typed_and_tabbed(app, pilot, "see @doc")
        assert prompt.text == "see @docs/"
        await pilot.press(*"sp", "tab")
        await pilot.pause()
        assert prompt.text == "see @docs/spec.md"
        assert prompt.cursor_location == (0, 17)
        assert app.focused is prompt
        assert app.candidates == []


async def test_tab_completes_after_an_at_on_a_later_line() -> None:
    app = FilesApp(holding_docs(MemoryFiles()))
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = await typed_and_tabbed(app, pilot, "one\nsee @docs/s")
        assert prompt.text == "one\nsee @docs/spec.md"


async def test_tab_shows_several_matches_until_the_text_changes() -> None:
    app = FilesApp(holding_docs(MemoryFiles()))
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = await typed_and_tabbed(app, pilot, "@do")
        assert prompt.text == "@do"
        assert app.candidates == ["docs/  done.md"]
        await pilot.press("n")
        await pilot.pause()
        assert app.candidates == ["docs/  done.md", None]
        await pilot.press("e")
        await pilot.pause()
        assert app.candidates == ["docs/  done.md", None]


async def test_tab_matching_nothing_leaves_the_text() -> None:
    app = FilesApp(holding_docs(MemoryFiles()))
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = await typed_and_tabbed(app, pilot, "@x")
        assert prompt.text == "@x"
        assert app.candidates == []


async def test_tab_away_from_an_at_types_nothing() -> None:
    app = FilesApp(holding_docs(MemoryFiles()))
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        prompt = await typed_and_tabbed(app, pilot, "see do")
        assert prompt.text == "see do"


async def test_text_typed_while_the_folder_is_listed_isnt_completed_over() -> None:
    files = holding_docs(TypingFiles("c"))
    app = FilesApp(files)
    async with app.run_test(size=(WIDTH, 30)) as pilot:
        files.prompt = app.query_one(ChatPrompt)
        prompt = await typed_and_tabbed(app, pilot, "@do")
        assert prompt.text == "@doc"
