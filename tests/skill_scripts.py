from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

type Main = Callable[[Sequence[str]], int]


def load_main(script: Path) -> Main:
    """The ``main`` of a skill's ``script``, run from its source rather than imported, so no
    bytecode cache lands in the skill's folder, which serves every file in it."""
    namespace: dict[str, object] = {"__name__": script.stem}
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), namespace)
    main = namespace["main"]
    assert callable(main)
    return cast(Main, main)
