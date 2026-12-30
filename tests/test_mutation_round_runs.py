import os
import signal
import subprocess
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from tests.git_repo import git
from tests.mutation_fakes import (
    ADULT_DIFF,
    ADULT_MUTANT,
    RULES,
    RULES_PATH,
    RULES_TEST,
    RULES_TREE,
    FakeMutmut,
    PlannedMutant,
    commit_all,
    make_project,
    make_tree,
    word_pyproject,
    write_files,
)
from tests.waiting import eventually_sync
from tools.affected_tests import ROOT
from tools.background_round import (
    Finished,
    Stopping,
    TimedOut,
    make_key,
    stop_group,
    write_finding,
)
from tools.mutation_round import (
    INTERRUPT,
    MIN_STEP,
    MUTANTS_FOLDER,
    MUTMUT_RUN,
    PROGRESS_FILE,
    RESERVE,
    Ports,
    Progress,
    list_change_lines,
    load_progress,
    main,
    prepare_stage,
    read_last_changes,
    read_mutants,
    run_command,
)

ZONES_MODULE = "orbit.agent.domain.zones"
BUDGET = timedelta(minutes=30)
ENVIRON = {"ORBIT_BACKGROUND_SECONDS": str(int(BUDGET.total_seconds()))}
ADULT_KEY = make_key("orbit.agent.domain.rules.is_adult", list_change_lines(ADULT_DIFF))
RERUN = [*MUTMUT_RUN, ADULT_MUTANT]
SHOW = ["show", ADULT_MUTANT]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path / "project", {RULES_PATH: RULES})


def plan(*codes: int) -> FakeMutmut:
    return FakeMutmut(RULES_PATH, {ADULT_MUTANT: PlannedMutant(2, ADULT_DIFF, codes)})


def run_round(project: Path, mutmut: FakeMutmut, kept: Path) -> int:
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: RULES_TREE, mutmut="mm")
    return main([str(kept)], ENVIRON, project, ports)


def list_findings(kept: Path) -> list[str]:
    return sorted(file.name for file in (kept / "findings").glob("*.md"))


def test_a_mutant_surviving_three_runs_becomes_a_finding_and_the_round_finishes(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mutmut = plan(0)
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands == [list(MUTMUT_RUN), SHOW, RERUN, RERUN]
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]
    finding = (tmp_path / "kept" / "findings" / f"{ADULT_KEY}.md").read_text()
    assert finding.startswith("Untested: orbit.agent.domain.rules.is_adult >= became >\n")
    assert "- tests/test_rules.py" in finding
    assert RULES.strip() in finding
    assert capsys.readouterr().out.endswith(
        "Mutated all 2 Domain files at " + git(project, "rev-parse", "--short=7", "HEAD") + ".\n"
    )


def test_a_mutant_no_test_reaches_becomes_a_finding_as_a_surviving_one_does(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(33)
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands == [list(MUTMUT_RUN), SHOW, RERUN, RERUN]
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]


def test_a_failed_show_breaks_the_round_without_showing_the_survivors_after_it(
    project: Path, tmp_path: Path
) -> None:
    second = ADULT_MUTANT.replace("_1", "_2")
    mutmut = FakeMutmut(
        RULES_PATH,
        {
            ADULT_MUTANT: PlannedMutant(2, ADULT_DIFF, (0,)),
            second: PlannedMutant(2, ADULT_DIFF, (0,)),
        },
        results={1: Finished(2, "show failed")},
    )
    assert run_round(project, mutmut, tmp_path / "kept") == 1
    assert mutmut.commands == [list(MUTMUT_RUN), SHOW]
    assert list_findings(tmp_path / "kept") == []


def test_mutmut_runs_in_the_kept_folder_with_the_file_s_config_and_one_worker(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(1)
    run_round(project, mutmut, tmp_path / "kept")
    stage = tmp_path / "kept" / "mutation"
    config = (stage / "setup.cfg").read_text()
    assert f"only_mutate = {RULES_PATH}\n" in config
    assert "pytest_add_cli_args_test_selection =\n    tests/test_rules.py\n" in config
    assert (stage / "src").resolve() == (project / "src").resolve()
    assert (stage / MUTANTS_FOLDER / f"{RULES_PATH}.meta").exists()
    assert mutmut.commands == [["run", "--max-children", "1"]]
    assert mutmut.timeouts == [BUDGET - RESERVE]


def test_the_stage_and_mutmut_carry_the_folders_the_tree_says_the_tests_read_and_import(
    tmp_path: Path,
) -> None:
    project = make_project(
        tmp_path / "project",
        {
            RULES_PATH: RULES,
            "docs/a.md": "",
            "tools/__init__.py": "",
            "web/a.ts": "",
            "tests/__init__.py": "",
            "tests/test_rules.py": "",
        },
    )
    mutmut = plan(1)
    tree = replace(
        RULES_TREE,
        reads={RULES_TEST: ("docs/*.md",)},
        import_roots={RULES_TEST: frozenset({"tools"}), "tests": frozenset({"web"})},
    )
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: tree, mutmut="mm")
    main([str(tmp_path / "kept")], ENVIRON, project, ports)
    stage = tmp_path / "kept" / "mutation"
    assert (stage / "docs").readlink() == project / "docs"
    assert (stage / "tools").readlink() == project / "tools"
    assert (stage / "web").readlink() == project / "web"
    assert "also_copy =\n    docs\n    tools\n    web\n" in (stage / "setup.cfg").read_text()


def test_the_stage_leaves_out_folders_the_files_import_but_the_tree_doesn_t_list(
    tmp_path: Path,
) -> None:
    project = make_project(
        tmp_path / "project",
        {
            RULES_PATH: RULES,
            "tools/__init__.py": "",
            "tests/__init__.py": "",
            "tests/test_rules.py": "import tools.ages\n",
        },
    )
    mutmut = plan(1)
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: RULES_TREE, mutmut="mm")
    main([str(tmp_path / "kept")], ENVIRON, project, ports)
    stage = tmp_path / "kept" / "mutation"
    assert not (stage / "tools").exists()
    assert "tools" not in (stage / "setup.cfg").read_text()


def test_a_killed_mutant_leaves_no_finding(project: Path, tmp_path: Path) -> None:
    mutmut = plan(1)
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert list_findings(tmp_path / "kept") == []


def test_a_mutant_killed_on_its_second_run_is_never_reported(project: Path, tmp_path: Path) -> None:
    mutmut = plan(0, 1)
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands == [list(MUTMUT_RUN), SHOW, RERUN]
    assert list_findings(tmp_path / "kept") == []


def test_a_round_out_of_time_exits_more_and_the_next_carries_on_from_its_runs(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mutmut = plan(0)
    mutmut.step = BUDGET - RESERVE - MIN_STEP + timedelta(seconds=1)
    assert run_round(project, mutmut, tmp_path / "kept") == 75
    assert mutmut.commands == [list(MUTMUT_RUN)]
    assert "Time's up: 1 of 2 Domain files mutated" in capsys.readouterr().out
    mutmut.step = timedelta(0)
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.runs == {ADULT_MUTANT: 3}
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]


def test_a_round_whose_time_ends_on_a_rerun_carries_on_from_the_runs_counted(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0)
    mutmut.results = {3: TimedOut()}
    assert run_round(project, mutmut, tmp_path / "kept") == 75
    assert load_progress(tmp_path / "kept" / "mutation").survivors[ADULT_KEY].runs == 2
    mutmut.results = {}
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands[4:] == [list(MUTMUT_RUN), RERUN]


def test_mutmut_timing_out_on_a_file_ends_the_round_with_more(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0)
    mutmut.results = {0: TimedOut()}
    assert run_round(project, mutmut, tmp_path / "kept") == 75


@pytest.mark.parametrize("failing", [0, 1, 2])
def test_mutmut_failing_breaks_the_round_naming_the_file_and_its_output(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], failing: int
) -> None:
    mutmut = plan(0)
    mutmut.results = {failing: Finished(1, "Failed to run clean test")}
    assert run_round(project, mutmut, tmp_path / "kept") == 1
    step = mutmut.commands[failing][0]
    assert capsys.readouterr().out.endswith(
        f"{RULES_PATH}: mutmut {step} exited 1.\nFailed to run clean test\n"
    )


def test_a_file_no_selected_test_reaches_is_done_without_findings(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0)
    mutmut.results = {
        0: Finished(1, "Stopping early, because we could not find any test case for any mutant.")
    }
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert list_findings(tmp_path / "kept") == []


def test_files_without_tests_or_functions_are_done_without_running_mutmut(
    tmp_path: Path,
) -> None:
    project = make_project(
        tmp_path / "project",
        {RULES_PATH: RULES, "src/orbit/agent/domain/constants.py": "LIMIT = 3\n"},
    )
    mutmut = plan(0)
    ports = Ports(
        run=mutmut,
        clock=mutmut.clock,
        read_tree=lambda root: replace(RULES_TREE, test_modules=frozenset()),
        mutmut="mm",
    )
    assert main([str(tmp_path / "kept")], ENVIRON, project, ports) == 0
    assert mutmut.commands == []
    assert tuple(load_progress(tmp_path / "kept" / "mutation").done) == (
        "src/orbit/agent/domain/__init__.py",
        "src/orbit/agent/domain/constants.py",
        RULES_PATH,
    )


def test_the_round_mutates_the_domain_modules_its_checkout_s_contract_names(
    tmp_path: Path,
) -> None:
    project = make_project(
        tmp_path / "project",
        {
            "pyproject.toml": word_pyproject(("orbit.agent.domain", "orbit.headless.new_rules")),
            "src/orbit/headless/new_rules.py": RULES,
            "src/orbit/headless/status.py": RULES,
        },
    )
    mutmut = plan(0)
    ports = Ports(
        run=mutmut,
        clock=mutmut.clock,
        read_tree=lambda root: replace(RULES_TREE, test_modules=frozenset()),
        mutmut="mm",
    )
    assert main([str(tmp_path / "kept")], ENVIRON, project, ports) == 0
    assert tuple(load_progress(tmp_path / "kept" / "mutation").done) == (
        "src/orbit/agent/domain/__init__.py",
        "src/orbit/headless/new_rules.py",
    )


def test_a_finished_commit_runs_nothing_more(project: Path, tmp_path: Path) -> None:
    mutmut = plan(1)
    run_round(project, mutmut, tmp_path / "kept")
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands == [list(MUTMUT_RUN)]


@pytest.mark.parametrize(
    "files",
    [{"docs/notes.md": "Notes.\n"}, {"tests/test_unrelated.py": "def test_it() -> None: ...\n"}],
)
def test_a_commit_changing_nothing_a_done_file_depends_on_runs_no_mutmut(
    project: Path, tmp_path: Path, files: dict[str, str]
) -> None:
    mutmut = plan(0)
    run_round(project, mutmut, tmp_path / "kept")
    write_files(project, files)
    commit_all(project, "elsewhere")
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands == [list(MUTMUT_RUN), SHOW, RERUN, RERUN]
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]


def test_a_commit_changing_the_domain_file_mutates_it_again(project: Path, tmp_path: Path) -> None:
    mutmut = plan(0)
    run_round(project, mutmut, tmp_path / "kept")
    write_files(project, {RULES_PATH: RULES + "\n\nLIMIT = 3\n"})
    commit_all(project, "change the rules")
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands[4:] == [list(MUTMUT_RUN), SHOW, RERUN]


def test_a_round_after_an_unrelated_commit_carries_on_from_the_file_it_stopped_on(
    tmp_path: Path,
) -> None:
    zones = "src/orbit/agent/domain/zones.py"
    project = make_project(tmp_path / "project", {RULES_PATH: RULES})
    commit_at(project, 1000, "--amend")
    write_files(project, {zones: "def zone() -> int:\n    return 1\n"})
    commit_at(project, 2000)
    mutmut = plan(0)
    mutmut.results = {1: TimedOut()}
    tree = make_tree({**RULES_TREE.imports, "tests.test_zones": frozenset({ZONES_MODULE})})
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: tree, mutmut="mm")
    assert main([str(tmp_path / "kept")], ENVIRON, project, ports) == 75
    assert zones in load_progress(tmp_path / "kept" / "mutation").done
    write_files(project, {"docs/notes.md": "Notes.\n"})
    commit_at(project, 3000)
    assert main([str(tmp_path / "kept")], ENVIRON, project, ports) == 0
    assert mutmut.commands[2:] == [list(MUTMUT_RUN), SHOW, RERUN, RERUN]


def test_an_unchanged_file_s_survivors_are_reported_without_showing_them_again(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0)
    mutmut.results = {2: TimedOut()}
    assert run_round(project, mutmut, tmp_path / "kept") == 75
    write_files(project, {"docs/notes.md": "Notes.\n"})
    commit_all(project, "docs")
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands[3:] == [list(MUTMUT_RUN), RERUN, RERUN]
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]


def test_a_survivor_is_reported_once_its_third_run_is_at_its_file_s_new_fingerprint(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0)
    mutmut.results = {3: TimedOut()}
    assert run_round(project, mutmut, tmp_path / "kept") == 75
    write_files(project, {RULES_PATH: RULES + "\n\nLIMIT = 3\n"})
    commit_all(project, "change the rules")
    mutmut.results = {}
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands[4:] == [list(MUTMUT_RUN), SHOW, RERUN]
    survivor = load_progress(tmp_path / "kept" / "mutation").survivors[ADULT_KEY]
    assert survivor.runs == 3
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]


def test_a_finding_whose_mutant_is_killed_on_a_new_commit_is_deleted(
    project: Path, tmp_path: Path
) -> None:
    mutmut = plan(0, 0, 0, 1)
    run_round(project, mutmut, tmp_path / "kept")
    assert list_findings(tmp_path / "kept") == [f"{ADULT_KEY}.md"]
    write_files(project, {"tests/test_rules.py": "def test_adult() -> None: ...\n"})
    commit_all(project, "test it")
    assert run_round(project, mutmut, tmp_path / "kept") == 0
    assert mutmut.commands[4:] == [list(MUTMUT_RUN), SHOW, RERUN]
    assert list_findings(tmp_path / "kept") == []


def test_a_finding_of_a_deleted_file_is_deleted(project: Path, tmp_path: Path) -> None:
    run_round(project, plan(0), tmp_path / "kept")
    (project / RULES_PATH).unlink()
    commit_all(project, "drop the rules")
    assert run_round(project, plan(0), tmp_path / "kept") == 0
    assert list_findings(tmp_path / "kept") == []
    assert load_progress(tmp_path / "kept" / "mutation").survivors == {}


def test_a_round_without_its_length_breaks_running_nothing(
    project: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mutmut = plan(0)
    ports = Ports(run=mutmut, clock=mutmut.clock, read_tree=lambda root: RULES_TREE, mutmut="mm")
    assert main([str(tmp_path / "kept")], {}, project, ports) == 1
    assert capsys.readouterr().out == "ORBIT_BACKGROUND_SECONDS isn't a whole number of seconds.\n"
    assert mutmut.commands == []


def test_a_checkout_git_can_t_read_breaks_the_round_with_git_s_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "project").mkdir()
    assert run_round(tmp_path / "project", plan(0), tmp_path / "kept") == 1
    assert capsys.readouterr().out.startswith("git rev-parse failed: fatal: not a git repository")


def commit_at(root: Path, stamp: int, *flags: str) -> None:
    git(root, "add", "-A")
    subprocess.run(
        ["git", "commit", "-q", *flags, "-m", "at"],
        cwd=root,
        env={**os.environ, "GIT_COMMITTER_DATE": f"@{stamp} +0000"},
        check=True,
    )


def test_the_last_change_of_each_file_comes_from_git_s_history(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {"a.py": "", "b.py": ""})
    commit_at(project, 1000, "--amend")
    write_files(project, {"a.py": "A = 1\n"})
    commit_at(project, 2000)
    assert read_last_changes(project, ["a.py", "b.py"]) == {"a.py": 2000, "b.py": 1000}


def test_files_are_mutated_most_recently_changed_first(tmp_path: Path) -> None:
    zones = "src/orbit/agent/domain/zones.py"
    project = make_project(tmp_path / "project", {RULES_PATH: RULES})
    commit_at(project, 1000, "--amend")
    write_files(project, {zones: "LIMIT = 3\n"})
    commit_at(project, 2000)
    run_round(project, plan(1), tmp_path / "kept")
    assert tuple(load_progress(tmp_path / "kept" / "mutation").done) == (
        zones,
        "src/orbit/agent/domain/__init__.py",
        RULES_PATH,
    )


def test_saved_progress_that_can_t_be_read_starts_afresh(tmp_path: Path) -> None:
    (tmp_path / PROGRESS_FILE).write_text("{not json")
    assert load_progress(tmp_path) == Progress()


def test_a_file_mutmut_hasn_t_mutated_has_no_mutants(tmp_path: Path) -> None:
    assert read_mutants(tmp_path, RULES_PATH) == ()


def test_the_stage_links_the_checkout_and_clears_mutmut_s_copies_but_its_results(
    tmp_path: Path,
) -> None:
    old, new, stage = tmp_path / "old", tmp_path / "new", tmp_path / "stage"
    for checkout in (old, new):
        write_files(checkout, {"src/a.py": "", "docs/a.md": ""})
    copies = stage / MUTANTS_FOLDER / "src"
    write_files(copies, {"a.py": "mutated", "a.py.meta": "{}", "skills/a.md": "old"})
    prepare_stage(stage, old, ("src", "docs", "uv.lock"), "[mutmut]\n")
    prepare_stage(stage, new, ("src", "docs", "uv.lock"), "[mutmut]\n")
    assert (stage / "src").readlink() == new / "src"
    assert (stage / "docs").readlink() == new / "docs"
    assert not (stage / "uv.lock").exists()
    assert (stage / "setup.cfg").read_text() == "[mutmut]\n"
    assert sorted(file.name for file in copies.rglob("*") if file.is_file()) == ["a.py.meta"]


def test_the_stage_leaves_a_linked_copies_folder_alone(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    write_files(elsewhere, {"a.py": "keep"})
    (tmp_path / "stage" / MUTANTS_FOLDER).mkdir(parents=True)
    (tmp_path / "stage" / MUTANTS_FOLDER / "src").symlink_to(elsewhere)
    prepare_stage(tmp_path / "stage", tmp_path, (), "[mutmut]\n")
    assert (elsewhere / "a.py").read_text() == "keep"


def test_a_finding_is_written_whole_under_its_key_with_no_temporary_left(tmp_path: Path) -> None:
    write_finding(tmp_path / "findings", "a-key", "Title\n")
    assert [file.name for file in (tmp_path / "findings").iterdir()] == ["a-key.md"]


def test_a_command_gives_its_exit_code_and_its_output(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-c",
        "import sys; print('out', flush=True); print('err', file=sys.stderr); sys.exit(3)",
    ]
    assert run_command(command, tmp_path, timedelta(seconds=30)) == Finished(3, "out\nerr\n")


def test_a_command_past_its_timeout_is_stopped(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    assert run_command(command, tmp_path, timedelta(seconds=0.5)) == TimedOut()


def start_waiting(tmp_path: Path, script: str) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        [sys.executable, "-c", script], cwd=tmp_path, text=True, start_new_session=True
    )
    eventually_sync(lambda: (tmp_path / "ready").exists(), timeout=30)
    return process


def is_gone(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except FileNotFoundError:
        return True


def test_stopping_a_command_interrupts_its_children_too(tmp_path: Path) -> None:
    script = (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path('child').write_text(str(child.pid))\n"
        "pathlib.Path('ready').touch()\n"
        "time.sleep(60)\n"
    )
    process = start_waiting(tmp_path, script)
    stop_group(process, INTERRUPT)
    assert process.returncode is not None
    eventually_sync(lambda: is_gone(int((tmp_path / "child").read_text())), timeout=10)


def test_stopping_a_command_that_ignores_the_interrupt_kills_it(tmp_path: Path) -> None:
    script = (
        "import pathlib, signal, time\n"
        "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "pathlib.Path('ready').touch()\n"
        "time.sleep(60)\n"
    )
    process = start_waiting(tmp_path, script)
    stop_group(process, Stopping(signal.SIGINT, timedelta(seconds=0.2)))
    assert process.returncode == -signal.SIGKILL


def test_a_command_that_can_t_start_exits_127_saying_why(tmp_path: Path) -> None:
    result = run_command([str(tmp_path / "missing")], tmp_path, timedelta(seconds=30))
    assert isinstance(result, Finished)
    assert result.code == 127
    assert result.output.startswith(f"Couldn't start {tmp_path / 'missing'}: ")


def test_the_script_starts_from_the_checkout_and_says_when_its_round_has_no_length() -> None:
    environ = {key: value for key, value in os.environ.items() if key != "ORBIT_BACKGROUND_SECONDS"}
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "mutation_round.py")],
        cwd=ROOT,
        env=environ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stdout) == (
        1,
        "ORBIT_BACKGROUND_SECONDS isn't a whole number of seconds.\n",
    )
