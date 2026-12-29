import re
from pathlib import Path

import pytest

from orbit.agent.domain.background_findings import FINDINGS_FOLDER
from orbit.agent.domain.background_tests import (
    BACKGROUND_SECONDS_VARIABLE,
    FINISHED_EXIT,
    MORE_EXIT,
)
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.triggers import EVENTS, SET_FINISHED, find_template_variables
from orbit.agent.external.skill_files import SKILL_DIRECTORY, read_skill_library
from orbit.protocol import BUILT_IN_ROLE_NAMES

OPENING = (
    "Suggestions for the project's verification: the planner proposes these, and the"
    " project's .orbit/config.toml decides what runs."
)
HEADER = "| Check | Catches | Tool | Command | Where it fits |"
FITS = re.compile(
    r"^task checks|^set `[a-z]+`, (every \d+ commits|nightly|by hand),"
    r" (holds merges|reports|reports to `[a-z-]+-reviewer`)$"
    r"|^background set `[a-z]+`, off until switched on, reports to `[a-z-]+-reviewer`$"
)
LENSES = {"tests-reviewer", "scaling-reviewer", "bugs-reviewer"}
RUNS = re.compile(r"\b(lizard|pytest|mutmut|hypothesis|mypy|gcovr|mull)\b\s+(runs|holds)", re.I)
LANGUAGES = ("python", "cpp")
LED_PROMPT = re.compile(r"to `([a-z-]+)`:\n\n```text\n.*?^```$", re.M | re.S)


def skill_text(skill: str, path: str) -> str:
    return (SKILL_DIRECTORY / skill / path).read_text(encoding="utf-8")


def table_rows(text: str) -> list[list[str]]:
    rows = [line for line in text.splitlines() if line.startswith("|")][2:]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


def suggested(skill: str) -> dict[str, list[str]]:
    return {row[0]: row for row in table_rows(skill_text(skill, "checks.md"))}


def reporting_lenses(skill: str) -> list[str]:
    return [row[4].rsplit("`", 2)[1] for row in suggested(skill).values() if "reports to" in row[4]]


@pytest.mark.parametrize("skill", LANGUAGES)
def test_a_language_skill_points_to_its_suggested_checks(skill: str) -> None:
    body = " ".join(skill_text(skill, "SKILL.md").split())
    assert f"## Suggested checks {OPENING}" in body
    assert f"Read `{skill}`'s `checks.md`." in body


@pytest.mark.parametrize("skill", LANGUAGES)
def test_a_language_skills_checks_open_saying_the_project_decides_what_runs(skill: str) -> None:
    text = " ".join(skill_text(skill, "checks.md").split())
    assert text.startswith(f"# Suggested checks {OPENING} {HEADER} ")


@pytest.mark.parametrize("skill", LANGUAGES)
def test_each_suggested_check_says_where_it_fits(skill: str) -> None:
    for check, row in suggested(skill).items():
        assert len(row) == 5, check
        assert FITS.search(row[4]), check


@pytest.mark.parametrize("skill", LANGUAGES)
def test_a_language_skill_states_no_check_as_one_that_runs(skill: str) -> None:
    for path in ("SKILL.md", "checks.md"):
        assert not RUNS.search(skill_text(skill, path)), path


def test_python_suggests_the_quick_checks_for_every_task_and_the_slow_ones_as_sets() -> None:
    rows = suggested("python")
    assert [rows[check][4] for check in rows] == [
        "task checks",
        "task checks",
        "task checks",
        "task checks",
        "task checks, with the test that counts parameters",
        "task checks",
        "background set `mutation`, off until switched on, reports to `tests-reviewer`",
        "task checks, inside the tests",
        "background set `fuzz`, off until switched on, reports to `bugs-reviewer`",
        "set `bench`, every 10 commits, reports to `scaling-reviewer`",
    ]
    assert "--cov-fail-under=100" in rows["Tests with 100% branch coverage"][3]
    assert "-C 6 -L 100" in rows["Function limits"][3]


def test_cpp_suggests_tsan_as_a_set_that_holds_merges() -> None:
    rows = suggested("cpp")
    assert rows["ThreadSanitizer"][4] == "set `tsan`, every 10 commits, holds merges"
    assert rows["Benchmarks"][4] == "set `bench`, every 10 commits, reports to `scaling-reviewer`"
    for check in ("Formatting", "clang-tidy", "Function limits", "Layers", "Coverage"):
        assert rows[check][4] == "task checks", check
    assert rows["AddressSanitizer and UBSan"][4] == "task checks"


def test_cpp_suggests_the_include_checker_it_ships_copied_to_tools() -> None:
    tool, command = suggested("cpp")["Layers"][2:4]
    assert command == "`python3 tools/check_includes.py`"
    assert (
        "`scripts/check_includes.py` (read with `read_skill`) to `tools/check_includes.py`" in tool
    )


@pytest.mark.parametrize("skill", LANGUAGES)
def test_each_reporting_set_names_a_shipped_lens_role(skill: str) -> None:
    lenses = set(reporting_lenses(skill))
    assert lenses <= LENSES
    assert lenses <= set(BUILT_IN_ROLE_NAMES)


@pytest.mark.parametrize("skill", LANGUAGES)
def test_each_lens_report_has_a_sample_prompt_using_only_set_finisheds_variables(
    skill: str,
) -> None:
    text = skill_text(skill, "checks.md")
    prompts = re.findall(r"^```text\n(.*?)^```$", text, re.M | re.S)
    assert len(prompts) == len(set(reporting_lenses(skill)))
    led = LED_PROMPT.findall(text)
    assert len(led) == len(prompts)
    assert set(led) == set(reporting_lenses(skill))
    for prompt in prompts:
        assert set(find_template_variables(prompt)) <= set(EVENTS[SET_FINISHED].variables)
        assert "{output}" in prompt


def test_no_shipped_skill_file_names_the_configurator(tmp_path: Path) -> None:
    library = read_skill_library(str(tmp_path))
    texts = {
        f"{name}/{path}": file.text
        for name, skill in library.skills.items()
        for path, file in skill.files.items()
    }
    assert "cpp/checks.md" in texts
    for path, text in texts.items():
        assert "configurator" not in text.lower(), path


def test_cpp_has_the_planners_task_copy_the_include_checker() -> None:
    tool = suggested("cpp")["Layers"][2]
    assert "which a task the planner plans copies from `cpp`'s" in tool


def test_python_offers_mutation_and_fuzz_as_background_sets_switched_off() -> None:
    rows = suggested("python")
    assert rows["Mutation testing"][4].startswith("background set `mutation`, off until")
    assert rows["Fuzzing"][4].startswith("background set `fuzz`, off until")
    assert not [check for check in rows if "anitizer" in check]
    body = " ".join(skill_text("python", "checks.md").split())
    assert "## Background sets" in body
    assert body.count("`[verification.sets.<name>]` table with `background = false`") == 1
    assert 'test -z "$survivors"' not in body
    assert "--benchmark-compare-fail=mean:10%" in rows["Benchmarks"][3]


@pytest.mark.parametrize("skill", LANGUAGES)
def test_a_language_skill_teaches_the_background_contract_the_runtime_holds(skill: str) -> None:
    body = " ".join(skill_text(skill, "checks.md").split())
    assert f"`{KEPT_TARGET}`" in body
    assert f"`{KEPT_TARGET}/{FINDINGS_FOLDER}/<key>.md`" in body
    assert f"`{BACKGROUND_SECONDS_VARIABLE}`" in body
    assert (
        f"exits {FINISHED_EXIT} when it has finished for this commit, {MORE_EXIT} when there's"
        " more to do" in body
    )


def test_python_points_mutation_and_fuzzing_at_their_lenses() -> None:
    body = " ".join(skill_text("python", "SKILL.md").split())
    assert (
        "mutation testing and fuzzing fit background sets reporting to `tests-reviewer` and"
        " `bugs-reviewer`" in body
    )
    assert "benchmarks a named set reporting to `scaling-reviewer`" in body


def test_cpp_offers_mutation_fuzz_and_sanitizers_as_background_sets_switched_off() -> None:
    rows = suggested("cpp")
    assert [rows[check][4] for check in ("Mutation testing", "Fuzzing", "Sanitizers")] == [
        "background set `mutation`, off until switched on, reports to `tests-reviewer`",
        "background set `fuzz`, off until switched on, reports to `bugs-reviewer`",
        "background set `sanitizers`, off until switched on, reports to `bugs-reviewer`",
    ]
    assert "`tsan` build" in rows["Sanitizers"][2]
    body = " ".join(skill_text("cpp", "checks.md").split())
    assert "## Background sets" in body
    assert body.count("`[verification.sets.<name>]` table with `background = false`") == 1
    assert "only after a full round on a newer commit without that report" in body
    assert "`-max_total_time`" in body


def fuzz_round(skill: str) -> str:
    bullets = skill_text(skill, "checks.md").split("The fuzz round, `tools/fuzz_round.py`:\n\n")[1]
    return " ".join(bullets.split("\n\n")[0].split())


def test_cpp_fuzz_round_keeps_each_targets_corpus_minimised_and_bounded() -> None:
    section = fuzz_round("cpp")
    assert "merges it with `-merge=1` into a fresh directory inside the kept folder" in section
    assert "only inputs that add coverage stay" in section
    assert "the corpus stays bounded" in section


def test_python_fuzz_round_keeps_hypothesiss_saved_inputs_bounded() -> None:
    section = fuzz_round("python")
    assert "a size the round script states" in section
    assert (
        "each current test, its failing inputs and its fuzz corpus alike, into a fresh" in section
    )
    assert (
        "dropping only the keys of tests that are gone and the progress saved for older versions"
        " of the tests" in section
    )
    assert "a fresh database inside the kept folder" in section


def test_cpp_points_mutation_fuzzing_and_sanitizers_at_their_lenses() -> None:
    body = " ".join(skill_text("cpp", "SKILL.md").split())
    assert (
        "mutation testing, fuzzing and sanitizers fit background sets, mutation testing reporting"
        " to `tests-reviewer` and fuzzing and sanitizers to `bugs-reviewer`" in body
    )
    assert "ThreadSanitizer a named set that holds merges" in body


def test_cpp_wraps_compare_py_so_a_slowdown_fails_the_step() -> None:
    text = skill_text("cpp", "checks.md")
    assert "sys.exit(1 if slow else 0)" in text


def test_cpp_sizes_each_builds_parallelism_without_a_shell() -> None:
    text = " ".join(skill_text("cpp", "checks.md").split())
    assert "`run-clang-tidy` take `-j N`" in text
    assert "`env CMAKE_BUILD_PARALLEL_LEVEL=N cmake --workflow --preset asan`" in text


def test_code_style_runs_mutation_testing_and_fuzzing_as_background_sets() -> None:
    body = " ".join(skill_text("code-style", "testing.md").split())
    assert "later check set" not in body.split("## Mutation testing")[1]
    assert body.count("background set, round after round while the project is in use") == 2
    assert "each surviving mutant reported once" in body
    assert "each problem reported once" in body
