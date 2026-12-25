from collections.abc import Mapping

import pytest

from tools.affected_tests import (
    Changes,
    PickedTest,
    RunAll,
    RunNone,
    RunPicked,
    TestTree,
    module_for_path,
    pick_tests,
    word_selection,
)


def build_tree(
    imports: Mapping[str, frozenset[str]],
    reads: Mapping[str, tuple[str, ...]] | None = None,
    spawners: frozenset[str] = frozenset(),
    driver_imports: frozenset[str] = frozenset(),
    plugins: frozenset[str] = frozenset(),
) -> TestTree:
    return TestTree(
        imports=imports,
        test_modules=frozenset(module for module in imports if module.startswith("tests.test_")),
        reads=reads or {},
        spawners=spawners,
        driver_imports=driver_imports,
        plugins=plugins,
    )


def change(*paths: str, deleted: frozenset[str] = frozenset()) -> Changes:
    return Changes(paths=frozenset(paths) | deleted, deleted=deleted)


def find_picked(selection: object) -> dict[str, tuple[str, ...]]:
    assert isinstance(selection, RunPicked)
    return {test.path: test.reasons for test in selection.picked}


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/orbit/a/b.py", "orbit.a.b"),
        ("src/orbit/a/__init__.py", "orbit.a"),
        ("src/orbit/__init__.py", "orbit"),
        ("tests/x.py", "tests.x"),
        ("tests/__init__.py", "tests"),
        ("src/orbit/x.json", None),
        ("src/other.py", None),
        ("tools/affected_tests.py", None),
        ("README.md", None),
    ],
)
def test_a_path_names_its_module_only_under_orbit_or_tests(path: str, module: str | None) -> None:
    assert module_for_path(path) == module


def test_a_test_importing_a_changed_module_through_a_helper_is_picked_and_others_are_not() -> None:
    tree = build_tree(
        {
            "tests.test_a": frozenset({"tests.helper"}),
            "tests.helper": frozenset({"orbit.a"}),
            "orbit.a": frozenset(),
            "tests.test_other": frozenset({"orbit.b"}),
            "orbit.b": frozenset(),
        }
    )
    assert find_picked(pick_tests(change("src/orbit/a.py"), tree)) == {
        "tests/test_a.py": ("imports orbit.a",)
    }


def test_a_changed_package_init_picks_a_test_importing_only_its_submodule() -> None:
    tree = build_tree(
        {"tests.test_sub": frozenset({"orbit.pkg.sub"}), "orbit.pkg.sub": frozenset()}
    )
    assert find_picked(pick_tests(change("src/orbit/pkg/__init__.py"), tree)) == {
        "tests/test_sub.py": ("imports orbit.pkg",)
    }


def test_an_added_test_module_is_picked_as_changed() -> None:
    tree = build_tree({"tests.test_b": frozenset()})
    assert find_picked(pick_tests(change("tests/test_b.py"), tree)) == {
        "tests/test_b.py": ("changed",)
    }


def test_a_test_still_importing_a_deleted_module_is_picked_and_the_module_is_no_source() -> None:
    tree = build_tree({"tests.test_c": frozenset({"orbit.gone"})})
    selection = pick_tests(
        change("src/orbit/kept.py", deleted=frozenset({"src/orbit/gone.py"})), tree
    )
    assert isinstance(selection, RunPicked)
    assert find_picked(selection) == {"tests/test_c.py": ("imports orbit.gone",)}
    assert selection.changed_modules == ("orbit.gone", "orbit.kept")
    assert selection.sources == ("src/orbit/kept.py",)


DOCS_READING_TREE = build_tree(
    {"tests.test_d": frozenset({"tests.docs_helper"}), "tests.docs_helper": frozenset()},
    reads={"tests.docs_helper": ("docs/x/*.md",)},
)


def test_a_test_whose_helper_reads_a_changed_doc_is_picked() -> None:
    assert find_picked(pick_tests(change("docs/x/a.md"), DOCS_READING_TREE)) == {
        "tests/test_d.py": ("reads docs/x/a.md",)
    }


def test_a_changed_doc_no_test_reads_picks_nothing() -> None:
    assert pick_tests(change("docs/y.md"), DOCS_READING_TREE) == RunNone()


def test_a_changed_web_file_no_test_reads_picks_nothing() -> None:
    assert pick_tests(change("web/src/app.ts"), DOCS_READING_TREE) == RunNone()


DRIVING_TREE = build_tree(
    {
        "tests.test_driving_skill": frozenset({"tests.driving_script"}),
        "tests.driving_script": frozenset(),
        "orbit.headless.exchange": frozenset({"orbit.protocol"}),
        "orbit.protocol": frozenset(),
    },
    driver_imports=frozenset({"orbit.headless.exchange"}),
)


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/orbit/headless/exchange.py", "orbit.headless.exchange"),
        ("src/orbit/protocol/__init__.py", "orbit.protocol"),
    ],
)
def test_the_driving_skill_test_is_picked_when_drive_py_reaches_a_changed_module(
    path: str, module: str
) -> None:
    assert find_picked(pick_tests(change(path), DRIVING_TREE)) == {
        "tests/test_driving_skill.py": (f"runs drive.py, which imports {module}",)
    }


SPAWNING_TREE = build_tree(
    {"tests.test_spawn": frozenset(), "tests.test_plain": frozenset(), "orbit.a": frozenset()},
    spawners=frozenset({"tests.test_spawn"}),
)


def test_every_spawner_is_picked_when_a_python_source_changes() -> None:
    assert find_picked(pick_tests(change("src/orbit/a.py"), SPAWNING_TREE)) == {
        "tests/test_spawn.py": ("starts a Python subprocess",)
    }


def test_no_spawner_is_picked_when_only_a_test_changes() -> None:
    assert find_picked(pick_tests(change("tests/test_plain.py"), SPAWNING_TREE)) == {
        "tests/test_plain.py": ("changed",)
    }


CONFTEST_TREE = build_tree(
    {
        "tests.conftest": frozenset({"tests.tmp_paths"}),
        "tests.tmp_paths": frozenset(),
        "tests.plugin": frozenset({"tests.plugin_helper"}),
        "tests.plugin_helper": frozenset(),
        "tests.test_a": frozenset({"tests.tmp_paths"}),
    },
    plugins=frozenset({"tests.plugin"}),
)


@pytest.mark.parametrize(
    "path", ["tests/tmp_paths.py", "tests/plugin.py", "tests/plugin_helper.py"]
)
def test_a_module_conftest_uses_changing_runs_everything(path: str) -> None:
    assert pick_tests(change(path), CONFTEST_TREE) == RunAll(
        f"{path} changed, which tests/conftest.py uses"
    )


SCRIPT_READING_TREE = build_tree(
    {"tests.test_script": frozenset()}, reads={"tests.test_script": ("scripts/*.py",)}
)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("tests/conftest.py", "tests/conftest.py changed"),
        ("pyproject.toml", "pyproject.toml changed"),
        ("uv.lock", "uv.lock changed"),
        ("src/orbit/x.json", "src/orbit/x.json changed, which isn't Python"),
        ("tests/snapshots/a.txt", "tests/snapshots/a.txt changed, which tests may read undeclared"),
        ("tools/affected_tests.py", "tools/affected_tests.py changed, which no READS names"),
    ],
)
def test_a_change_no_module_rule_covers_runs_everything(path: str, reason: str) -> None:
    assert pick_tests(change(path), SCRIPT_READING_TREE) == RunAll(reason)


def test_the_first_trigger_over_the_sorted_paths_names_the_full_run() -> None:
    selection = pick_tests(
        change("uv.lock", "pyproject.toml", "src/orbit/a.py"), SCRIPT_READING_TREE
    )
    assert selection == RunAll("pyproject.toml changed")


def test_a_path_outside_the_known_roots_that_a_test_reads_picks_it_rather_than_everything() -> None:
    assert find_picked(pick_tests(change("scripts/x.py"), SCRIPT_READING_TREE)) == {
        "tests/test_script.py": ("reads scripts/x.py",)
    }


def test_a_test_reached_many_ways_gives_its_reasons_in_order_and_names_the_first_module() -> None:
    tree = build_tree(
        {
            "tests.test_x": frozenset({"orbit.a", "orbit.b", "orbit.c"}),
            "tests.test_y": frozenset({"orbit.b"}),
            "tests.test_driving_skill": frozenset(),
            "orbit.a": frozenset(),
            "orbit.b": frozenset(),
            "orbit.c": frozenset(),
        },
        reads={"tests.test_x": ("docs/*.md",)},
        spawners=frozenset({"tests.test_x"}),
    )
    selection = pick_tests(
        change(
            "tests/test_x.py", "src/orbit/c.py", "src/orbit/a.py", "src/orbit/b.py", "docs/a.md"
        ),
        tree,
    )
    assert selection == RunPicked(
        picked=(
            PickedTest(
                "tests/test_x.py",
                (
                    "changed",
                    "imports orbit.a (and 2 more)",
                    "reads docs/a.md",
                    "starts a Python subprocess",
                ),
            ),
            PickedTest("tests/test_y.py", ("imports orbit.b",)),
        ),
        changed_modules=("orbit.a", "orbit.b", "orbit.c", "tests.test_x"),
        sources=("src/orbit/a.py", "src/orbit/b.py", "src/orbit/c.py"),
        total=3,
    )


def test_a_picked_selection_is_worded_with_its_counts_modules_and_reasons() -> None:
    selection = RunPicked(
        picked=(
            PickedTest("tests/test_x.py", ("changed", "imports orbit.a (and 2 more)")),
            PickedTest("tests/test_y.py", ("imports orbit.b",)),
        ),
        changed_modules=("orbit.a", "orbit.b"),
        sources=("src/orbit/a.py", "src/orbit/b.py"),
        total=595,
    )
    assert word_selection(selection) == (
        "Affected tests only (2 of 595 modules); verification runs the full suite.",
        "Changed modules: orbit.a, orbit.b",
        "tests/test_x.py: changed; imports orbit.a (and 2 more)",
        "tests/test_y.py: imports orbit.b",
    )


def test_a_picked_selection_with_no_changed_module_says_none() -> None:
    selection = RunPicked(
        picked=(PickedTest("tests/test_d.py", ("reads docs/x/a.md",)),),
        changed_modules=(),
        sources=(),
        total=4,
    )
    assert word_selection(selection)[1] == "Changed modules: none"


def test_a_full_run_is_worded_with_its_reason() -> None:
    assert word_selection(RunAll("pyproject.toml changed")) == (
        "Full suite: pyproject.toml changed.",
    )


def test_no_affected_tests_are_worded_as_such() -> None:
    assert word_selection(RunNone()) == (
        "No tests affected: none of the changed files is one a Python test reads.",
    )
