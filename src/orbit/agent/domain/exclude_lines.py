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
    updated = remove_exclude_lines(text.splitlines() if text is not None else [], header, paths)
    return None if updated is None else "".join(f"{line}\n" for line in updated)
