from collections.abc import Collection, Sequence


def add_exclude_lines(
    lines: Sequence[str], header: str, paths: Collection[str]
) -> tuple[str, ...] | None:
    new = sorted(set(paths) - set(lines))
    if not new:
        return None
    heading = () if header in lines else (header,)
    return (*lines, *heading, *new)


def add_exclude_text(text: str | None, header: str, paths: Collection[str]) -> str | None:
    updated = add_exclude_lines(text.splitlines() if text is not None else [], header, paths)
    return None if updated is None else "\n".join(updated) + "\n"
