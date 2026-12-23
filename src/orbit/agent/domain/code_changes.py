import posixpath
from collections.abc import Collection, Sequence
from fnmatch import fnmatchcase

from orbit.agent.domain.mapped_paths import is_code_file, is_mapped

MANIFEST_NAMES = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "poetry.lock",
        "Pipfile",
        "Pipfile.lock",
        "setup.cfg",
        "requirements*.txt",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "CMakeLists.txt",
        "CMakePresets.json",
        "vcpkg.json",
        "conanfile.txt",
        "meson.build",
        "Makefile",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "Gemfile",
        "Gemfile.lock",
        "Dockerfile",
        "Containerfile",
    }
)


def changes_code(changed: Collection[str], mapped_paths: Sequence[str]) -> bool:
    return any(_is_code(path, mapped_paths) for path in changed)


def _is_code(path: str, mapped_paths: Sequence[str]) -> bool:
    mapped = bool(mapped_paths) and is_mapped(path, mapped_paths)
    return mapped or is_code_file(path) or _is_manifest(path)


def _is_manifest(path: str) -> bool:
    name = posixpath.basename(path)
    return any(fnmatchcase(name, pattern) for pattern in MANIFEST_NAMES)
