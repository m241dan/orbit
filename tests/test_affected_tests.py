import ast
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from tests.command_fakes import FakeRun
from tests.git_repo import commit_file, git, init_repo
from tools.affected_tests import (
    CHANGED_SINCE,
    ROOT,
    Changes,
    InvalidReads,
    PickedTest,
    RunAll,
    RunNone,
    RunPicked,
    TestTree,
    build_dependencies,
    build_omit_matcher,
    find_module,
    find_plugins,
    list_changes,
    main,
    name_path,
    pick_tests,
    read_reads,
    read_tree,
    run_in,
    run_selection,
    turn_edges,
    walk_edges,
    word_selection,
)

READS = ["skills/driving-orbit/scripts/drive.py"]

READS_REFUSAL = "READS isn't a non-empty list of string literals"

FULL_RUN = [
    sys.executable,
    "-m",
    "pytest",
    "-m",
    "not podman",
    "--durations=25",
    "--durations-min=0.5",
    "--cov",
    "--cov-fail-under=100",
]


def build_tree(
    imports: Mapping[str, frozenset[str]],
    reads: Mapping[str, tuple[str, ...]] | None = None,
    spawners: frozenset[str] = frozenset(),
    driver_imports: frozenset[str] = frozenset(),
    plugins: frozenset[str] = frozenset(),
) -> TestTree:
    return TestTree(
        imports=imports,
        import_roots={},
        test_modules=frozenset(module for module in imports if module.startswith("tests.test_")),
        reads=reads or {},
        spawners=spawners,
        starters={},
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
    assert find_module(path) == module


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


def test_a_source_coverage_omits_is_no_source(tmp_path: Path) -> None:
    tree = build_tree({"tests.test_c": frozenset({"orbit.a", "orbit.__main__"})})
    selection = pick_tests(
        change("src/orbit/__main__.py", "src/orbit/a.py"),
        tree,
        build_omit_matcher(tmp_path, ("*/orbit/__main__.py",)),
    )
    assert isinstance(selection, RunPicked)
    assert selection.sources == ("src/orbit/a.py",)


@pytest.mark.parametrize(
    ("pattern", "path", "is_omitted"),
    [
        ("__main__.py", "src/orbit/__main__.py", True),
        ("src/orbit/generated/*.py", "src/orbit/generated/x.py", True),
        ("src/orbit/generated/*.py", "src/orbit/generated/sub/x.py", False),
        ("src/**/gen.py", "src/gen.py", True),
        ("src/**/gen.py", "src/a/gen.py", True),
        ("*/orbit/__main__.py", "src/orbit/__main__.py", True),
        ("*/orbit/__main__.py", "src/orbit/a.py", False),
    ],
)
def test_omit_patterns_match_the_sources_coverage_omits(
    tmp_path: Path, pattern: str, path: str, is_omitted: bool
) -> None:
    assert build_omit_matcher(tmp_path, (pattern,))(path) is is_omitted


def test_no_omit_patterns_omit_no_source(tmp_path: Path) -> None:
    assert not build_omit_matcher(tmp_path, ())("src/orbit/a.py")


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
    {
        "tests.test_spawn": frozenset(),
        "tests.test_plain": frozenset({"tests.helper"}),
        "tests.helper": frozenset(),
        "tests.fake_script": frozenset(),
        "orbit.a": frozenset(),
    },
    reads={"tests.test_plain": ("docs/read.md",)},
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


def test_every_spawner_is_picked_when_a_script_under_tests_changes() -> None:
    assert find_picked(pick_tests(change("tests/fake_script.py"), SPAWNING_TREE)) == {
        "tests/test_spawn.py": ("starts a Python subprocess",)
    }


def test_a_changed_test_helper_picks_its_importers_and_every_spawner() -> None:
    assert find_picked(pick_tests(change("tests/helper.py"), SPAWNING_TREE)) == {
        "tests/test_plain.py": ("imports tests.helper",),
        "tests/test_spawn.py": ("starts a Python subprocess",),
    }


def test_no_spawner_is_picked_when_only_a_file_a_test_reads_changes() -> None:
    assert find_picked(pick_tests(change("docs/read.md"), SPAWNING_TREE)) == {
        "tests/test_plain.py": ("reads docs/read.md",)
    }


STARTING_TREE = replace(
    build_tree(
        {
            "tests.test_a": frozenset({"tests.helper"}),
            "tests.test_b": frozenset({"tests.mid"}),
            "tests.test_plain": frozenset({"tests.other"}),
            "tests.mid": frozenset({"tests.helper"}),
            "tests.helper": frozenset(),
            "tests.other": frozenset(),
            "tests.fake_x": frozenset(),
            "tests.fake_y": frozenset(),
            "orbit.x": frozenset(),
        },
        spawners=frozenset({"tests.test_own"}),
    ),
    starters={"tests.helper": frozenset({"fake_x.py"})},
)


def test_tests_reaching_a_starter_of_a_changed_script_are_picked_naming_it() -> None:
    assert find_picked(pick_tests(change("tests/fake_x.py"), STARTING_TREE)) == {
        "tests/test_a.py": ("starts tests/fake_x.py through tests/helper.py",),
        "tests/test_b.py": ("starts tests/fake_x.py through tests/helper.py",),
    }


def test_tests_reaching_a_starter_of_a_deleted_script_are_picked_naming_it() -> None:
    changes = change(deleted=frozenset({"tests/fake_x.py"}))
    assert find_picked(pick_tests(changes, STARTING_TREE)) == {
        "tests/test_a.py": ("starts tests/fake_x.py through tests/helper.py",),
        "tests/test_b.py": ("starts tests/fake_x.py through tests/helper.py",),
    }


def test_a_starter_of_another_script_picks_nothing_when_a_script_changes() -> None:
    assert pick_tests(change("tests/fake_y.py"), STARTING_TREE) == RunNone()


def test_a_starter_s_importers_are_not_picked_when_a_python_source_changes() -> None:
    tree = replace(STARTING_TREE, test_modules=STARTING_TREE.test_modules | {"tests.test_own"})
    assert find_picked(pick_tests(change("src/orbit/x.py"), tree)) == {
        "tests/test_own.py": ("starts a Python subprocess",)
    }


def test_a_test_reaching_two_starters_names_the_first() -> None:
    tree = replace(
        STARTING_TREE,
        imports={**STARTING_TREE.imports, "tests.test_a": frozenset({"tests.helper", "tests.a"})},
        starters={**STARTING_TREE.starters, "tests.a": frozenset({"fake_x.py"})},
    )
    picked = find_picked(pick_tests(change("tests/fake_x.py"), tree))
    assert picked["tests/test_a.py"] == ("starts tests/fake_x.py through tests/a.py",)


CONFTEST_TREE = build_tree(
    {
        "tests.conftest": frozenset({"tests.tmp_paths", "orbit.a"}),
        "tests.tmp_paths": frozenset(),
        "tests.plugin": frozenset({"tests.plugin_helper", "orbit.p"}),
        "tests.plugin_helper": frozenset(),
        "tests.test_a": frozenset({"tests.tmp_paths"}),
        "tests.test_b": frozenset({"orbit.a", "tests.helper"}),
        "tests.helper": frozenset(),
        "orbit.a": frozenset(),
        "orbit.p": frozenset(),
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


def test_an_orbit_module_conftest_imports_changing_picks_its_importers_rather_than_everything() -> (
    None
):
    assert find_picked(pick_tests(change("src/orbit/a.py"), CONFTEST_TREE)) == {
        "tests/test_b.py": ("imports orbit.a",)
    }


def test_an_orbit_module_a_plugin_imports_changing_picks_nothing_rather_than_everything() -> None:
    assert pick_tests(change("src/orbit/p.py"), CONFTEST_TREE) == RunNone()


def test_a_helper_conftest_doesn_t_reach_changing_picks_only_its_importers() -> None:
    assert find_picked(pick_tests(change("tests/helper.py"), CONFTEST_TREE)) == {
        "tests/test_b.py": ("imports tests.helper",)
    }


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
                    "imports orbit.a and 2 more",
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
            PickedTest("tests/test_x.py", ("changed", "imports orbit.a and 2 more")),
            PickedTest("tests/test_y.py", ("imports orbit.b",)),
        ),
        changed_modules=("orbit.a", "orbit.b"),
        sources=("src/orbit/a.py", "src/orbit/b.py"),
        total=595,
    )
    assert word_selection(selection) == (
        "Affected tests only (2 of 595 modules); verification runs the full suite.",
        "Changed modules: orbit.a, orbit.b",
        "tests/test_x.py: changed; imports orbit.a and 2 more",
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


@pytest.mark.parametrize("environ", [{}, {CHANGED_SINCE: ""}])
def test_without_a_base_main_says_so_and_runs_the_full_suite(
    environ: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = FakeRun(3)
    assert main(environ, tmp_path, run) == 3
    assert capsys.readouterr().out == "Full suite: ORBIT_CHANGED_SINCE isn't set.\n"
    assert run.commands == [FULL_RUN]


def test_the_changes_are_the_modified_deleted_and_untracked_unignored_files(repo: Path) -> None:
    commit_file(repo, "b.txt", "two\n", "add b")
    tree_id = git(repo, "rev-parse", "HEAD^{tree}")
    (repo / "a.txt").write_text("changed\n")
    (repo / "b.txt").unlink()
    (repo / "c.txt").write_text("new\n")
    (repo / ".git" / "info" / "exclude").write_text("ignored.log\n")
    (repo / "ignored.log").write_text("noise\n")
    assert list_changes(tree_id, repo) == Changes(
        paths=frozenset({"a.txt", "b.txt", "c.txt"}), deleted=frozenset({"b.txt"})
    )


def test_an_unknown_tree_id_runs_the_full_suite_with_git_s_reason(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    unknown = "0" * 40
    run = FakeRun(0)
    assert main({CHANGED_SINCE: unknown}, repo, run) == 0
    first_line = capsys.readouterr().out.splitlines()[0]
    prefix = f"Full suite: git couldn't list the changes since {unknown}: "
    assert first_line.startswith(prefix)
    assert first_line.removeprefix(prefix) == f"{read_git_diff_refusal(repo, unknown)}."
    assert run.commands == [FULL_RUN]


def read_git_diff_refusal(repo: Path, since: str) -> str:
    result = subprocess.run(
        ["git", "diff", "--name-only", "--end-of-options", since, "--"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    refusal = result.stderr.splitlines()[0]
    assert refusal.startswith("fatal: ")
    return refusal


PICKED = RunPicked(
    picked=(PickedTest("tests/test_a.py", ("changed",)), PickedTest("tests/test_b.py", ("x",))),
    changed_modules=("orbit.a",),
    sources=("src/orbit/a.py", "src/orbit/b.py"),
    total=9,
)
PICKED_RUN = [
    sys.executable,
    "-m",
    "pytest",
    "-m",
    "not podman",
    "--durations=25",
    "--durations-min=0.5",
    "tests/test_a.py",
    "tests/test_b.py",
    "--cov",
    "--cov-report=",
    "--cov-fail-under=0",
]


PICKED_REPORT = [
    sys.executable,
    "-m",
    "coverage",
    "report",
    "--include=src/orbit/a.py,src/orbit/b.py",
    "--fail-under=100",
]


def test_picked_tests_run_then_coverage_of_exactly_the_changed_sources() -> None:
    run = FakeRun(0, 2)
    assert run_selection(PICKED, run) == 2
    assert run.commands == [PICKED_RUN, PICKED_REPORT]


@pytest.mark.parametrize("report_code", [0, 2])
def test_picked_tests_all_deselected_go_on_to_the_coverage_report(report_code: int) -> None:
    run = FakeRun(5, report_code)
    assert run_selection(PICKED, run) == report_code
    assert run.commands == [PICKED_RUN, PICKED_REPORT]


def test_picked_tests_all_deselected_with_no_changed_source_pass() -> None:
    run = FakeRun(5)
    assert run_selection(RunPicked(PICKED.picked, (), (), 9), run) == 0
    assert run.commands == [PICKED_RUN]


def test_a_full_run_collecting_no_tests_fails_with_pytest_s_code() -> None:
    run = FakeRun(pytest.ExitCode.NO_TESTS_COLLECTED)
    assert run_selection(RunAll("reason"), run) == pytest.ExitCode.NO_TESTS_COLLECTED
    assert run.commands == [FULL_RUN]


def test_failing_picked_tests_return_their_code_without_coverage() -> None:
    run = FakeRun(1)
    assert run_selection(PICKED, run) == 1
    assert run.commands == [PICKED_RUN]


def test_picked_tests_with_no_changed_source_return_pytest_s_code() -> None:
    run = FakeRun(0)
    assert run_selection(RunPicked(PICKED.picked, (), (), 9), run) == 0
    assert run.commands == [PICKED_RUN]


def test_no_affected_tests_run_nothing() -> None:
    run = FakeRun()
    assert run_selection(RunNone(), run) == 0
    assert run.commands == []


def test_a_command_runs_in_the_root_and_gives_its_exit_code(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-c",
        "import pathlib, sys; pathlib.Path('ran').touch(); sys.exit(4)",
    ]
    assert run_in(tmp_path, command) == 4
    assert (tmp_path / "ran").exists()


@pytest.fixture(scope="session")
def repository_tree() -> TestTree:
    return read_tree(ROOT)


def test_this_repository_s_tree_is_read_only(repository_tree: TestTree) -> None:
    mappings = (
        repository_tree.imports,
        repository_tree.import_roots,
        repository_tree.reads,
        repository_tree.starters,
    )
    for mapping in mappings:
        with pytest.raises(TypeError):
            mapping["tests.conftest"] = frozenset()  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        repository_tree.spawners = frozenset()  # type: ignore[misc]


def test_this_repository_s_tree_has_its_driver_conftest_spawner_and_reads(
    repository_tree: TestTree,
) -> None:
    assert "orbit.headless.drive_progress" in repository_tree.driver_imports
    assert "tests.tmp_paths" in repository_tree.imports["tests.conftest"]
    assert "tests.git_repo" in repository_tree.plugins
    assert "pytester" not in repository_tree.plugins
    assert "tests.test_acp_client" in repository_tree.spawners
    assert "tests.test_affected_tests" in repository_tree.test_modules
    assert repository_tree.reads["tests.protocol_docs"] == ("docs/protocol/*.md",)


@pytest.mark.parametrize(
    "path",
    ["tools/affected_tests.py", "scripts/new_script.py", ".github/workflows/ci.yml"],
)
def test_this_repository_s_tools_scripts_and_ci_changing_run_everything(
    path: str, repository_tree: TestTree
) -> None:
    assert pick_tests(change(path), repository_tree) == RunAll(
        f"{path} changed, which no READS names"
    )


@pytest.mark.parametrize(
    "paths",
    [("spec/lint/flag.py",), ("spec/orbit.toml", "spec/bug-regression/test_x.py")],
)
def test_a_change_only_under_spec_picks_nothing(
    paths: tuple[str, ...], repository_tree: TestTree
) -> None:
    assert pick_tests(change(*paths), repository_tree) == RunNone()


def test_a_deleted_spec_file_picks_nothing(repository_tree: TestTree) -> None:
    gone = frozenset({"spec/lint/flag.py"})
    assert pick_tests(change(deleted=gone), repository_tree) == RunNone()


def test_a_change_under_spec_and_elsewhere_picks_as_the_other_paths_alone(
    repository_tree: TestTree,
) -> None:
    alone = pick_tests(change("src/orbit/wording.py"), repository_tree)
    assert isinstance(alone, RunPicked)
    assert pick_tests(change("spec/x", "src/orbit/wording.py"), repository_tree) == alone


def test_a_change_under_spec_and_a_tool_runs_everything_for_the_tool(
    repository_tree: TestTree,
) -> None:
    selection = pick_tests(change("spec/x", "tools/spec_checks.py"), repository_tree)
    assert selection == RunAll("tools/spec_checks.py changed, which no READS names")


def test_this_repository_s_tests_running_a_changed_fake_script_are_picked(
    repository_tree: TestTree,
) -> None:
    picked = find_picked(pick_tests(change("tests/fake_claude.py"), repository_tree))
    assert picked["tests/test_claude_cli.py"] == ("starts a Python subprocess",)


@pytest.mark.parametrize("test", ["tests/test_runner_server.py", "tests/test_podman_gateway.py"])
def test_this_repository_s_tests_running_fake_podman_through_a_helper_are_picked(
    test: str, repository_tree: TestTree
) -> None:
    picked = find_picked(pick_tests(change("tests/fake_podman.py"), repository_tree))
    assert "starts tests/fake_podman.py through tests/podman_calls.py" in picked[test]


def list_unimported_sources(tree: TestTree) -> frozenset[str]:
    imported = {target for targets in tree.imports.values() for target in targets}
    return frozenset(module for module in tree.imports if module.startswith("orbit.")) - imported


def find_unimported_source(tree: TestTree) -> str:
    paths = (f"src/{name_path(module)}" for module in list_unimported_sources(tree))
    return min(path for path in paths if (ROOT / path).exists())


def test_this_repository_s_fake_importers_without_a_spawn_of_their_own_skip_a_source_change(
    repository_tree: TestTree,
) -> None:
    path = find_unimported_source(repository_tree)
    module = find_module(path)
    assert module is not None
    reaching = walk_edges(turn_edges(build_dependencies(repository_tree)), frozenset({module}))
    fake_importers = {
        test
        for test in repository_tree.test_modules
        if "tests.agent_fakes" in repository_tree.imports[test]
    }
    picked = find_picked(pick_tests(change(path), repository_tree))
    skipped = sorted(
        name_path(test) for test in fake_importers - repository_tree.spawners - reaching
    )
    assert skipped
    assert skipped[0] not in picked
    assert len(picked) < len(fake_importers) // 2


@pytest.mark.parametrize("path", ["docs/glossary.md", "docs/writing/x.md"])
def test_this_repository_s_docs_paths_the_tracked_file_check_misses_pick_the_config_tests(
    path: str, repository_tree: TestTree
) -> None:
    picked = find_picked(pick_tests(change(path), repository_tree))
    assert picked["tests/test_config_file.py"] == (f"reads {path}",)


def test_this_repository_s_docs_paths_the_unit_tests_match_leave_the_config_tests_out(
    repository_tree: TestTree,
) -> None:
    picked = find_picked(pick_tests(change("docs/verification/steps.md"), repository_tree))
    assert "tests/test_config_file.py" not in picked


def write_files(root: Path, files: Mapping[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


PROJECT_FILES = {
    "src/orbit/__init__.py": "",
    "src/orbit/a.py": "import orbit.gone\nfrom orbit.sub import thing\nfrom orbit.kept import *\n",
    "src/orbit/kept.py": "",
    "src/orbit/scripts/loose.py": "import orbit.kept\n",
    "tests/__init__.py": "",
    "tests/conftest.py": 'pytest_plugins = ["pytester", "tests.helper"]\n',
    "tests/helper.py": 'READS = ["docs/*.md"]\nimport orbit.a\n',
    "tests/test_rel.py": "import sys\nfrom . import helper\nfrom .helper import READS\n",
    "tests/runs.py": 'import sys\nCOMMAND = (sys.executable, "fake_s.py", "other.py")\n',
    "tests/fake_s.py": "",
    "skills/driving-orbit/scripts/drive.py": "import os\nfrom orbit import kept\n",
}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for package in ("orbit", "tests"):
        monkeypatch.delitem(sys.modules, package)
    return write_files(tmp_path / "project", PROJECT_FILES)


def test_imports_of_modules_that_don_t_exist_join_the_graph_s_imports(project: Path) -> None:
    tree = read_tree(project)
    assert tree.imports["orbit.a"] >= {"orbit", "orbit.gone", "orbit.sub", "orbit.sub.thing"}
    assert "orbit.kept.*" not in tree.imports["orbit.a"]
    assert tree.imports["tests.test_rel"] == {"tests.helper", "tests.helper.READS"}
    assert "orbit.kept" in tree.imports["orbit.scripts.loose"]


def test_a_small_project_s_tree_has_its_tests_reads_spawners_driver_and_plugins(
    project: Path,
) -> None:
    tree = read_tree(project)
    assert tree.test_modules == {"tests.test_rel"}
    assert tree.reads == {"tests.helper": ("docs/*.md",)}
    assert tree.spawners == set()
    assert tree.starters == {"tests.runs": {"fake_s.py", "other.py"}}
    assert tree.driver_imports == {"orbit", "orbit.kept"}
    assert tree.plugins == {"tests.helper"}


def test_a_small_project_s_tree_keeps_each_module_s_import_roots_beyond_its_packages(
    project: Path,
) -> None:
    write_files(
        project,
        {
            "tests/test_tools.py": "import os.path, tools.ages\nfrom tests.helper import READS\n",
            "tests/pack/__init__.py": "from .. import helper\nfrom .near import x\nimport tools\n",
            "tests/pack/near.py": "x = 1\n",
        },
    )
    tree = read_tree(project)
    assert tree.import_roots["tests.test_tools"] == {"os", "tools", "tests"}
    assert tree.import_roots["tests.pack"] == {"tests", "tools"}
    assert tree.imports["tests.test_tools"] == {"tests.helper", "tests.helper.READS"}


def test_a_small_project_s_starter_of_a_deleted_script_picks_its_importers(
    project: Path,
) -> None:
    write_files(
        project,
        {
            "tests/runs.py": 'import sys\nCOMMAND = (sys.executable, "fake_x.py")\n',
            "tests/test_runs.py": "from tests import runs\n",
        },
    )
    changes = change(deleted=frozenset({"tests/fake_x.py"}))
    assert find_picked(pick_tests(changes, read_tree(project))) == {
        "tests/test_runs.py": ("starts tests/fake_x.py through tests/runs.py",)
    }


STARTER_FILTER_FILES = {
    "tests/names.py": 'COMMAND = ("fake_s.py",)\n',
    "tests/test_names.py": "from tests import names\n",
    "tests/test_spawns.py": 'import sys\nCOMMAND = (sys.executable, "fake_s.py")\n',
    "src/orbit/starts.py": 'import sys\nCOMMAND = (sys.executable, "fake_s.py")\n',
    "tests/test_src.py": "import orbit.starts\n",
    "tests/quotes.py": "import sys\nCOMMAND = (sys.executable, 'fake_s.py')\n",
    "tests/test_quotes.py": "from tests import quotes\n",
    "tests/test_runs.py": "from tests import runs\n",
}


def test_only_helpers_under_tests_with_sys_executable_start_the_scripts_they_quote(
    project: Path,
) -> None:
    tree = read_tree(write_files(project, STARTER_FILTER_FILES))
    assert tree.starters == {
        "tests.runs": {"fake_s.py", "other.py"},
        "tests.quotes": {"fake_s.py"},
    }
    assert find_picked(pick_tests(change("tests/fake_s.py"), tree)) == {
        "tests/test_quotes.py": ("starts tests/fake_s.py through tests/quotes.py",),
        "tests/test_runs.py": ("starts tests/fake_s.py through tests/runs.py",),
        "tests/test_spawns.py": ("starts a Python subprocess",),
    }


@pytest.mark.parametrize(
    ("name", "text", "error"),
    [
        ("src/orbit/kept.py", "def (:\n", "couldn't read the imports: invalid syntax"),
        ("tests/helper.py", "READS = [1]\n", f"couldn't read the imports: {READS_REFUSAL}"),
        (
            "tests/conftest.py",
            "pytest_plugins = [1]\n",
            "couldn't read the imports: pytest_plugins isn't a list of strings",
        ),
        (
            "tests/conftest.py",
            "pytest_plugins = ('tests.helper',)\n",
            "couldn't read the imports: pytest_plugins isn't a list of strings",
        ),
    ],
)
def test_a_source_that_can_t_be_read_runs_the_full_suite(
    project: Path, name: str, text: str, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    tree_id = commit_project(project)
    write_files(project, {name: text})
    run = FakeRun(0)
    assert main({CHANGED_SINCE: tree_id}, project, run) == 0
    assert capsys.readouterr().out.startswith(f"Full suite: {error}")
    assert run.commands == [FULL_RUN]


@pytest.mark.parametrize(
    ("source", "reads"),
    [
        ("READS = ['docs/a.md', 'docs/*.md']\n", ("docs/a.md", "docs/*.md")),
        ("READS: list[str] = ['docs/a.md']\n", ("docs/a.md",)),
        ("READS = ['docs/a.md']\nREADS = ['docs/b.md']\n", ("docs/b.md",)),
        ("READS = ['docs/a.md']\nREADS: list[str]\n", ("docs/a.md",)),
        ("def f():\n    READS = ['docs/a.md']\n", None),
        ("OTHER = ['docs/a.md']\n", None),
        ("READS = ['docs/a.md', NAME]\n", InvalidReads(READS_REFUSAL)),
        ("READS = []\n", InvalidReads(READS_REFUSAL)),
        ("READS = ('docs/a.md',)\n", InvalidReads(READS_REFUSAL)),
        ("READS = [1]\n", InvalidReads(READS_REFUSAL)),
        ("READS = ['docs/a.md']\nREADS = [1]\n", InvalidReads(READS_REFUSAL)),
    ],
)
def test_reads_is_the_last_module_level_list_of_string_literals(
    source: str, reads: tuple[str, ...] | InvalidReads | None
) -> None:
    assert read_reads(source) == reads


@pytest.mark.parametrize(
    ("source", "plugins"),
    [
        ("pytest_plugins = ['a', 'b']\n", ("a", "b")),
        ("pytest_plugins: list[str] = ['a']\n", ("a",)),
        ("pytest_plugins = ['a']\npytest_plugins = ['b']\n", ("b",)),
        ("pytest_plugins = ['a']\npytest_plugins: list[str]\n", ("a",)),
        ("pytest_plugins = []\n", ()),
        ("def f():\n    pytest_plugins = ['a']\n", ()),
        ("OTHER = ['a']\n", ()),
    ],
)
def test_pytest_plugins_is_the_last_module_level_list_of_string_literals(
    source: str, plugins: tuple[str, ...]
) -> None:
    assert find_plugins(ast.parse(source)) == plugins


@pytest.mark.parametrize(
    "source",
    [
        "pytest_plugins = ('a',)\n",
        "pytest_plugins = ['a', NAME]\n",
        "pytest_plugins = [1]\n",
        "pytest_plugins = ['a']\npytest_plugins = 'b'\n",
    ],
)
def test_pytest_plugins_that_isn_t_a_list_of_string_literals_is_refused(source: str) -> None:
    with pytest.raises(ValueError, match="pytest_plugins isn't a list of strings"):
        find_plugins(ast.parse(source))


def test_a_module_with_annotated_reads_is_picked_when_a_path_it_reads_changes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_files(
        project,
        {"tests/test_doc.py": 'READS: list[str] = ["docs/x.md"]\n', "docs/x.md": "old\n"},
    )
    tree_id = commit_project(project)
    write_files(project, {"docs/x.md": "new\n"})
    run = FakeRun(0)
    assert main({CHANGED_SINCE: tree_id}, project, run) == 0
    assert "tests/test_doc.py: reads docs/x.md" in capsys.readouterr().out.splitlines()
    assert run.commands[0][7] == "tests/test_doc.py"


@pytest.mark.parametrize("pattern", ["*/orbit/__main__.py", "__main__.py"])
def test_a_change_to_only_a_source_coverage_omits_runs_its_tests_without_a_report(
    project: Path, pattern: str
) -> None:
    write_files(
        project,
        {
            "pyproject.toml": f'[tool.coverage.run]\nomit = ["{pattern}"]\n',
            "src/orbit/__main__.py": "",
            "tests/test_main.py": "import orbit.__main__\n",
        },
    )
    tree_id = commit_project(project)
    write_files(project, {"src/orbit/__main__.py": "VALUE = 1\n"})
    run = FakeRun(0, 1)
    assert main({CHANGED_SINCE: tree_id}, project, run) == 0
    assert [command[7] for command in run.commands] == ["tests/test_main.py"]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[tool\n", "couldn't read coverage's omit patterns: "),
        (
            "[tool.coverage.run]\nomit = [1]\n",
            "couldn't read coverage's omit patterns: omit isn't a list of strings",
        ),
    ],
)
def test_coverage_omit_patterns_that_can_t_be_read_run_the_full_suite(
    project: Path, text: str, error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    write_files(project, {"pyproject.toml": text})
    tree_id = commit_project(project)
    write_files(project, {"src/orbit/kept.py": "VALUE = 1\n"})
    run = FakeRun(0)
    assert main({CHANGED_SINCE: tree_id}, project, run) == 0
    assert capsys.readouterr().out.startswith(f"Full suite: {error}")
    assert run.commands == [FULL_RUN]


def commit_project(project: Path) -> str:
    init_repo(project)
    git(project, "add", ".")
    git(project, "commit", "-q", "-m", "start")
    return git(project, "rev-parse", "HEAD^{tree}")


def test_a_change_since_a_tree_runs_the_tests_it_affects_and_its_coverage(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree_id = commit_project(project)
    write_files(project, {"src/orbit/kept.py": "VALUE = 1\n"})
    run = FakeRun(0, 0)
    assert main({CHANGED_SINCE: tree_id}, project, run) == 0
    assert capsys.readouterr().out.splitlines()[0] == (
        "Affected tests only (1 of 1 modules); verification runs the full suite."
    )
    assert run.commands[0][3:] == [
        "-m",
        "not podman",
        "--durations=25",
        "--durations-min=0.5",
        "tests/test_rel.py",
        "--cov",
        "--cov-report=",
        "--cov-fail-under=0",
    ]
    assert run.commands[1][-2] == "--include=src/orbit/kept.py"
