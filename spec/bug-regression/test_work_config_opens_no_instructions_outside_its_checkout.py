import os
import sys
from collections.abc import Callable
from pathlib import Path

from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.external.config_file import load_checks

_watched: list[str] = []
_opened: list[str] = []


def _record_open(event: str, args: tuple[object, ...]) -> None:
    if event == "open" and _watched and isinstance(args[0], (str, os.PathLike)):
        _opened.append(os.path.realpath(os.fspath(args[0])))


sys.addaudithook(_record_open)


def _list_opened(outside: Path, load: Callable[[], object]) -> list[str]:
    target = os.path.realpath(outside)
    _watched.append(target)
    _opened.clear()
    try:
        load()
    except ChecksUnreadable:
        pass
    finally:
        _watched.clear()
    return [path for path in _opened if path == target]


def test_work_config_naming_an_instructions_file_outside_its_checkout_opens_no_host_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "checkout"
    (root / ".orbit").mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("a host file the coder should never reach\n")
    text = '[roles.reviewer]\ninstructions = "../../outside.md"\n'

    opened = _list_opened(outside, lambda: load_checks(str(root), text, tmp_path / "config"))

    assert opened == []
