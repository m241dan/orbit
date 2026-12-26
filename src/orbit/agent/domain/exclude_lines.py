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
    updated = add_exclude_lines(_split_lines(text), header, paths)
    return None if updated is None else _join_lines(updated)


def remove_exclude_lines(
    lines: Sequence[str], header: str, paths: Collection[str]
) -> tuple[str, ...] | None:
    if header not in lines:
        return None
    start = lines.index(header)
    owned = tuple(lines[start + 1 :])
    kept = tuple(line for line in owned if line not in paths)
    if kept == owned:
        return None
    heading = (header,) if kept else ()
    return (*lines[:start], *heading, *kept)


def remove_exclude_text(text: str | None, header: str, paths: Collection[str]) -> str | None:
    updated = remove_exclude_lines(_split_lines(text), header, paths)
    return None if updated is None else _join_lines(updated)


def _split_lines(text: str | None) -> list[str]:
    return [] if text is None else text.splitlines()


def _join_lines(lines: Sequence[str]) -> str:
    return "".join(f"{line}\n" for line in lines)
