import posixpath
from collections.abc import Collection, Iterable

from orbit.agent.domain.skills import SkillMapping

CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".h",
        ".hh",
        ".hpp",
        ".rs",
        ".go",
        ".java",
        ".kt",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".cs",
        ".swift",
        ".rb",
    }
)


def list_mapped_paths(mappings: Iterable[SkillMapping]) -> tuple[str, ...]:
    return tuple(path for mapping in mappings for path in mapping.paths)


def is_mapped_code(path: str, mapped_paths: Collection[str]) -> bool:
    return is_code_file(path) and is_mapped(path, mapped_paths)


def is_mapped(path: str, mapped_paths: Collection[str]) -> bool:
    roots = [posixpath.normpath(mapped) for mapped in mapped_paths]
    return not roots or any(_inside(path, root) for root in roots)


def is_code_file(path: str) -> bool:
    return posixpath.splitext(path)[1] in CODE_EXTENSIONS


def _inside(path: str, root: str) -> bool:
    return root in (".", path) or path.startswith(f"{root}/")
