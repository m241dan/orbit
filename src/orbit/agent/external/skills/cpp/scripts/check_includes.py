import re
import sys
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath

RULES_FILE = "include-rules.toml"

STD = "std"

SOURCE_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"})

BUILD_TREE = "CMakeCache.txt"

INCLUDE = re.compile(r'^\s*#\s*include\s*(<[^>\n]+>|"[^"\n]+")')

C_HEADERS = frozenset(
    {
        "assert.h",
        "complex.h",
        "ctype.h",
        "errno.h",
        "fenv.h",
        "float.h",
        "inttypes.h",
        "iso646.h",
        "limits.h",
        "locale.h",
        "math.h",
        "setjmp.h",
        "signal.h",
        "stdalign.h",
        "stdarg.h",
        "stdatomic.h",
        "stdbit.h",
        "stdbool.h",
        "stdckdint.h",
        "stddef.h",
        "stdint.h",
        "stdio.h",
        "stdlib.h",
        "stdnoreturn.h",
        "string.h",
        "tgmath.h",
        "threads.h",
        "time.h",
        "uchar.h",
        "wchar.h",
        "wctype.h",
    }
)

type Rules = Mapping[PurePosixPath, tuple[str, ...]]


class RulesError(Exception):
    pass


def main(argv: Sequence[str]) -> int:
    root = parse_root(argv)
    rules_path = root / RULES_FILE
    try:
        rules = read_rules(rules_path)
    except RulesError as error:
        print(f"{rules_path}: {error}", file=sys.stderr)
        return 2
    violations = find_violations(root, rules)
    for violation in violations:
        print(violation)
    return 1 if violations else 0


def parse_root(argv: Sequence[str]) -> Path:
    return Path(argv[1] if len(argv) > 1 else ".")


def find_violations(root: Path, rules: Rules) -> list[str]:
    return [line for path in find_sources(root) for line in check_file(root, path, rules)]


def read_rules(path: Path) -> Rules:
    """Raises :class:`RulesError` when the file is missing, can't be read, or isn't valid rules."""
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RulesError("not found.") from None
    except OSError as error:
        raise RulesError(f"couldn't be read: {error.strerror}.") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise RulesError(f"isn't valid TOML: {error}.") from None
    return parse_rules(document)


def parse_rules(document: Mapping[str, object]) -> Rules:
    """Raises :class:`RulesError` when ``document`` has keys but ``rules``, or its ``rules`` isn't a
    table mapping directories under the root to lists of prefixes.
    """
    unknown = sorted(set(document) - {"rules"})
    if unknown:
        raise RulesError(f"has unknown keys: {', '.join(unknown)}.")
    table = document.get("rules")
    if not isinstance(table, dict):
        raise RulesError(
            "needs a [rules] table mapping each directory to its allowed include prefixes."
        )
    return {
        parse_directory(directory): parse_prefixes(directory, prefixes)
        for directory, prefixes in table.items()
    }


def parse_directory(directory: str) -> PurePosixPath:
    """Raises :class:`RulesError` when ``directory`` is absolute or climbs out of the root."""
    path = PurePosixPath(directory)
    if path.is_absolute() or ".." in path.parts:
        raise RulesError(f'"{directory}" isn\'t a directory under the root.')
    return path


def parse_prefixes(directory: str, prefixes: object) -> tuple[str, ...]:
    """Raises :class:`RulesError` when ``prefixes`` isn't a list of strings."""
    if not isinstance(prefixes, list) or not all(isinstance(p, str) for p in prefixes):
        raise RulesError(f'rules for "{directory}" must be a list of include prefixes.')
    return tuple(prefix.rstrip("/") for prefix in prefixes)


def find_sources(directory: Path) -> Iterator[Path]:
    for entry in list_visible(directory):
        if entry.is_dir():
            yield from find_sources(entry) if is_checked_directory(entry) else ()
        elif entry.suffix in SOURCE_SUFFIXES:
            yield entry


def list_visible(directory: Path) -> list[Path]:
    return sorted(entry for entry in directory.iterdir() if not entry.name.startswith("."))


def is_checked_directory(directory: Path) -> bool:
    return not directory.is_symlink() and not (directory / BUILD_TREE).exists()


def check_file(root: Path, path: Path, rules: Rules) -> list[str]:
    relative = PurePosixPath(path.relative_to(root).as_posix())
    listed = find_listed_directory(relative.parent, rules)
    if listed is None:
        return [f"{relative}: no rules cover {relative.parent}"]
    text = path.read_text(encoding="utf-8", errors="replace")
    return [
        f"{relative}:{number}: {include} isn't allowed in {listed}"
        for number, include in find_includes(text)
        if not is_allowed(include, rules[listed])
    ]


def find_listed_directory(directory: PurePosixPath, rules: Rules) -> PurePosixPath | None:
    candidates = (directory, *directory.parents)
    return next((candidate for candidate in candidates if candidate in rules), None)


def find_includes(text: str) -> Iterator[tuple[int, str]]:
    for number, line in enumerate(text.splitlines(), start=1):
        match = INCLUDE.match(line)
        if match:
            yield number, match.group(1)


def is_allowed(include: str, prefixes: tuple[str, ...]) -> bool:
    header = include[1:-1]
    named = any(is_under(header, prefix) for prefix in prefixes)
    return named or (STD not in prefixes and is_standard(include))


def is_under(header: str, prefix: str) -> bool:
    return header == prefix or header.startswith(f"{prefix}/")


def is_standard(include: str) -> bool:
    header = include[1:-1]
    bare = include.startswith("<") and "/" not in header and not PurePosixPath(header).suffix
    return header in C_HEADERS or bare


if __name__ == "__main__":
    sys.exit(main(sys.argv))
