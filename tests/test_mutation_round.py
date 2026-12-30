import builtins
import importlib.util
import sys
import tomllib
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.domain.background_findings import (
    MAX_FINDING_BYTES,
    MAX_FINDING_KEY_CHARACTERS,
    parse_finding_key,
)
from orbit.agent.domain.mounts import KEPT_TARGET
from tests.mutation_fakes import (
    ADULT_DIFF,
    ADULT_MUTANT,
    RULES,
    RULES_MODULE,
    RULES_PATH,
    RULES_TEST,
    make_tree,
)
from tools.affected_tests import ROOT
from tools.background_round import (
    Broken,
    Finished,
    Ran,
    TimedOut,
    find_kept,
    make_key,
    parse_budget,
)
from tools.mutation_round import (
    DOMAIN_MODULES_CONTRACT,
    MIN_STEP,
    RESERVE,
    Candidate,
    Finding,
    Mutant,
    Progress,
    RoundFinished,
    RoundMore,
    Shown,
    ShownFile,
    Stopped,
    Survivor,
    build_blob_index,
    build_graph,
    find_exit_code,
    find_function_source,
    find_shown,
    find_step_timeout,
    fingerprint_file,
    fingerprint_files,
    finish_progress,
    has_functions,
    is_domain_module,
    is_domain_path,
    is_surviving,
    is_unreached,
    judge_mutmut,
    keep_first,
    list_change_lines,
    list_domain_modules,
    list_domain_paths,
    list_fingerprinted_paths,
    list_gone_findings,
    list_imported_roots,
    list_read_roots,
    list_reruns,
    list_stale_findings,
    list_test_modules_used,
    name_function,
    number_mutant,
    order_by_change,
    parse_blobs,
    parse_last_changes,
    parse_mutants,
    pick_file_tests,
    pick_findings,
    pick_stage_roots,
    record_first_runs,
    record_reruns,
    record_shown,
    start_progress,
    strip_show_heading,
    word_change,
    word_finding,
    word_mutmut_config,
    word_outcome,
    word_title,
)

READS = ["pyproject.toml"]

FINGERPRINT = "a" * 64
OTHER_FINGERPRINT = "b" * 64
OTHER_PATH = "src/orbit/agent/domain/other.py"
ADULT_SHOWN = Shown(key="adult", diff=ADULT_DIFF)


def make_candidate(name: str = ADULT_MUTANT, line: int = 2, key: str = "adult") -> Candidate:
    return Candidate(Mutant(name, 0, line), key, ADULT_DIFF)


def survive(progress: Progress, candidate: Candidate, runs: int) -> Progress:
    first = record_first_runs(progress, RULES_PATH, frozenset({candidate.key}), FINGERPRINT)
    return repeat_reruns(first, (frozenset({candidate.key}),) * (runs - 1))


def repeat_reruns(progress: Progress, reruns: tuple[frozenset[str], ...]) -> Progress:
    if not reruns:
        return progress
    rerun = record_reruns(progress, reruns[0], reruns[0], FINGERPRINT)
    return repeat_reruns(rerun, reruns[1:])


@pytest.mark.parametrize(
    ("path", "is_domain"),
    [
        ("src/orbit/agent/domain/memory.py", True),
        ("src/orbit/agent/domain/__init__.py", True),
        ("src/orbit/protocol/batches.py", True),
        ("src/orbit/headless/status_report.py", True),
        ("src/orbit/headless/status.py", False),
        ("src/orbit/web/rules.py", True),
        ("src/orbit/web/relay.py", False),
        ("src/orbit/tracing/redaction.py", True),
        ("src/orbit/agent/application/memory.py", False),
        ("src/orbit/agent/domain/not-a-module.py", False),
        ("src/orbit/agent/domain/notes.md", False),
        ("tests/test_memory.py", False),
    ],
)
def test_domain_files_are_the_layers_domain_modules(path: str, is_domain: bool) -> None:
    assert is_domain_path(path, read_domain_modules()) is is_domain


def test_domain_paths_are_listed_sorted_without_the_others() -> None:
    paths = ["src/orbit/protocol/b.py", "src/orbit/cli.py", "src/orbit/agent/domain/a.py"]
    expected = ("src/orbit/agent/domain/a.py", "src/orbit/protocol/b.py")
    assert list_domain_paths(paths, read_domain_modules()) == expected


DOMAIN_FRAGMENT = """
[[tool.importlinter.contracts]]
name = "Something else"
source_modules = ["orbit.cli"]

[[tool.importlinter.contracts]]
name = "Domain modules"
source_modules = ["orbit.agent.domain", "orbit.headless.status_report", "orbit.headless.new_rules"]
"""

TODAYS_DOMAIN_MODULES = {
    "orbit.agent.domain",
    "orbit.protocol",
    "orbit.tracing.redaction",
    "orbit.web.rules",
    "orbit.web.closes",
    "orbit.headless.overview_progress",
    "orbit.headless.overview_policy",
    "orbit.headless.bundle_progress",
    "orbit.headless.task_landing",
    "orbit.headless.batch_status",
    "orbit.headless.batch_progress",
    "orbit.headless.habitat_progress",
    "orbit.headless.exchange_progress",
    "orbit.headless.status_progress",
    "orbit.headless.status_report",
    "orbit.headless.drive_progress",
}


MUTATION_ROUND = ROOT / "tools" / "mutation_round.py"


def read_domain_modules() -> tuple[str, ...]:
    return list_domain_modules((ROOT / "pyproject.toml").read_text())


def read_contract_modules(name: str) -> set[str]:
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text())
    contracts = settings["tool"]["importlinter"]["contracts"]
    contract = next(each for each in contracts if each["name"] == name)
    return set(contract["source_modules"])


def test_the_domain_modules_are_exactly_the_domain_contracts_modules() -> None:
    assert set(read_domain_modules()) == read_contract_modules(DOMAIN_MODULES_CONTRACT)


def test_the_domain_modules_are_the_ones_mutated_before_the_contract_owned_them() -> None:
    assert set(read_domain_modules()) == TODAYS_DOMAIN_MODULES


def test_every_headless_rules_module_is_a_domain_module() -> None:
    headless = read_contract_modules("Headless rules do no I/O")
    assert headless <= set(read_domain_modules())


def test_a_module_added_to_the_domain_contract_is_a_domain_module() -> None:
    domain_modules = list_domain_modules(DOMAIN_FRAGMENT)
    assert is_domain_module("orbit.headless.new_rules", domain_modules)
    assert not is_domain_module("orbit.cli", domain_modules)


def test_a_module_added_to_the_domain_contract_has_its_path_listed() -> None:
    paths = ["src/orbit/headless/new_rules.py", "src/orbit/headless/status.py"]
    expected = ("src/orbit/headless/new_rules.py",)
    assert list_domain_paths(paths, list_domain_modules(DOMAIN_FRAGMENT)) == expected


def test_the_domain_modules_are_read_from_their_contract_alone() -> None:
    expected = ("orbit.agent.domain", "orbit.headless.status_report", "orbit.headless.new_rules")
    assert list_domain_modules(DOMAIN_FRAGMENT) == expected


def refuse_reading(*arguments: object, **keywords: object) -> None:
    raise AssertionError(f"read {arguments}")


def test_importing_the_round_reads_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("fresh_mutation_round", MUTATION_ROUND)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    monkeypatch.setattr(builtins, "open", refuse_reading)
    monkeypatch.setattr(Path, "read_text", refuse_reading)
    monkeypatch.setattr(Path, "read_bytes", refuse_reading)
    spec.loader.exec_module(module)
    assert module.list_domain_modules(DOMAIN_FRAGMENT)


def test_the_last_change_of_each_file_is_its_newest_commit() -> None:
    log = "@300\n\na.py\nb.py\n@200\n\nb.py\nc.py\n"
    assert parse_last_changes(log) == {"a.py": 300, "b.py": 300, "c.py": 200}


def test_an_empty_log_has_no_changes() -> None:
    assert parse_last_changes("") == {}


@pytest.mark.parametrize(
    ("changes", "order"),
    [
        ({"a.py": 1, "b.py": 2, "c.py": 3}, ("c.py", "b.py", "a.py")),
        ({"a.py": 5, "b.py": 5, "c.py": 1}, ("a.py", "b.py", "c.py")),
        ({"a.py": 5, "c.py": 9}, ("b.py", "c.py", "a.py")),
    ],
)
def test_files_are_ordered_most_recently_changed_first(
    changes: dict[str, int], order: tuple[str, ...]
) -> None:
    assert order_by_change(["a.py", "b.py", "c.py"], changes) == order


def test_a_file_s_tests_are_those_that_reach_it_through_imports() -> None:
    graph = build_graph(
        make_tree(
            {
                "tests.test_direct": frozenset({RULES_MODULE}),
                "tests.test_helped": frozenset({"tests.helper"}),
                "tests.helper": frozenset({RULES_MODULE}),
                "tests.test_other": frozenset({"orbit.agent.domain.other"}),
            }
        )
    )
    assert pick_file_tests(graph, RULES_PATH) == ("tests.test_direct", "tests.test_helped")


def test_a_path_that_names_no_module_has_no_tests() -> None:
    assert pick_file_tests(build_graph(make_tree({})), "src/orbit/notes.md") == ()


def test_the_roots_the_tests_read_are_copied_but_for_src_tests_and_wildcards() -> None:
    tree = make_tree({RULES_TEST: frozenset({"tests.helper"}), "tests.helper": frozenset()})
    reads = {
        "tests.helper": ("docs/protocol/*.md", "skills/a/**", "src/orbit/x.md", "tests/f.json"),
        RULES_TEST: ("pyproject.toml", "[ab]/x"),
        "tests.unused": ("web/src/**",),
    }
    graph = build_graph(tree.__class__(**{**tree.__dict__, "reads": reads}))
    assert list_read_roots(graph, [RULES_TEST]) == ("docs", "pyproject.toml", "skills")


def test_the_imported_roots_are_the_folders_the_used_test_modules_import() -> None:
    graph = build_graph(
        make_tree(
            {
                RULES_TEST: frozenset({"tests.helper", RULES_MODULE}),
                "tests.helper": frozenset(),
                "tests.test_other": frozenset(),
            },
            {
                RULES_TEST: frozenset({"os", "orbit", "tests"}),
                "tests.helper": frozenset({"tools"}),
                "tests.test_other": frozenset({"web"}),
            },
        )
    )
    folders = frozenset({"tools", "tests", "web", "src"})
    assert list_imported_roots(graph, [RULES_TEST], folders) == ("tools",)


def test_the_test_modules_used_are_the_tests_their_helpers_and_the_conftest_s() -> None:
    graph = build_graph(
        make_tree(
            {
                RULES_TEST: frozenset({"tests.helper", RULES_MODULE}),
                "tests.helper": frozenset(),
                "tests.conftest": frozenset({"tests.stand_ins"}),
                "tests.stand_ins": frozenset(),
                "tests.test_other": frozenset({"tests.unused"}),
            }
        )
    )
    assert list_test_modules_used(graph, [RULES_TEST]) == (
        "tests",
        "tests.conftest",
        "tests.helper",
        "tests.stand_ins",
        RULES_TEST,
    )


def test_the_stage_roots_are_the_imported_folders_but_src_tests_and_unsafe_names() -> None:
    imported = {"tools", "os", "tests", "src", "web", "a b", "orbit"}
    folders = frozenset({"tools", "tests", "src", "web", "a b", "docs"})
    assert pick_stage_roots(imported, folders) == ("tools", "web")


@pytest.mark.parametrize(
    ("value", "budget"),
    [
        ("1800", timedelta(seconds=1800)),
        ("1", timedelta(seconds=1)),
        (None, None),
        ("", None),
        ("0", None),
        ("-5", None),
        ("1.5", None),
        ("²", None),
        ("9" * 10, None),
    ],
)
def test_the_round_s_length_is_whole_seconds(value: str | None, budget: timedelta | None) -> None:
    assert parse_budget(value) == budget


@pytest.mark.parametrize(
    ("left", "timeout"),
    [
        (timedelta(minutes=30), timedelta(minutes=30) - RESERVE),
        (RESERVE + MIN_STEP, MIN_STEP),
        (RESERVE + MIN_STEP - timedelta(seconds=1), None),
        (timedelta(0), None),
    ],
)
def test_a_step_starts_only_with_enough_time_left_and_ends_before_the_reserve(
    left: timedelta, timeout: timedelta | None
) -> None:
    now = timedelta(hours=1)
    assert find_step_timeout(now + left, now) == timeout


def test_mutmut_s_config_names_the_file_its_tests_its_folder_and_leaves_strings_alone() -> None:
    config = word_mutmut_config(RULES_PATH, ["tests/test_a.py", "tests/test_b.py"], ["docs"])
    assert config == (
        "[mutmut]\n"
        "source_paths = src\n"
        "mutants_dir = mutants\n"
        f"only_mutate = {RULES_PATH}\n"
        "pytest_add_cli_args_test_selection =\n"
        "    tests/test_a.py\n"
        "    tests/test_b.py\n"
        "pytest_add_cli_args =\n"
        "    -n\n"
        "    0\n"
        "also_copy =\n"
        "    docs\n"
        "disable_mutation_types = string\n"
        "use_git_change_detection = false\n"
    )


def test_mutmut_s_config_leaves_out_an_empty_list() -> None:
    assert "also_copy" not in word_mutmut_config(RULES_PATH, ["tests/test_a.py"], [])


def test_mutmut_s_results_give_each_mutant_its_exit_code_and_line() -> None:
    text = (
        '{"exit_code_by_key": {"m__mutmut_1": 0, "m__mutmut_2": null}, '
        '"source_span_by_key": {"m__mutmut_1": [7, 4, 7, 9]}, "durations_by_key": {}}'
    )
    assert parse_mutants(text) == (Mutant("m__mutmut_1", 0, 7), Mutant("m__mutmut_2", None, 0))


@pytest.mark.parametrize(
    ("mutant", "function"),
    [
        (ADULT_MUTANT, "orbit.agent.domain.rules.is_adult"),
        ("orbit.agent.domain.rules.xǁRuleǁcheck__mutmut_3", "orbit.agent.domain.rules.Rule.check"),
    ],
)
def test_a_mutant_names_its_function_in_full(mutant: str, function: str) -> None:
    assert name_function(mutant) == function


@pytest.mark.parametrize(
    ("exit_code", "surviving"),
    [(0, True), (33, True), (1, False), (3, False), (36, False), (None, False)],
)
def test_a_mutant_survives_when_its_tests_pass_or_no_test_reaches_it(
    exit_code: int | None, surviving: bool
) -> None:
    assert is_surviving(exit_code) == surviving


@pytest.mark.parametrize(("name", "number"), [(ADULT_MUTANT, 1), ("m__mutmut_x", 0)])
def test_a_mutant_s_number_is_its_suffix(name: str, number: int) -> None:
    assert number_mutant(name) == number


def test_the_change_is_the_diff_s_removed_and_added_lines() -> None:
    assert list_change_lines(ADULT_DIFF) == ("-    return age >= 18", "+    return age > 18")


def test_the_same_function_and_change_keep_their_key_when_the_code_moves_down() -> None:
    moved = ADULT_DIFF.replace("@@ -1,2 +1,2 @@", "@@ -11,2 +11,2 @@")
    function = "orbit.agent.domain.rules.is_adult"
    assert make_key(function, list_change_lines(moved)) == make_key(
        function, list_change_lines(ADULT_DIFF)
    )


def test_another_change_of_the_same_function_has_another_key() -> None:
    function = "orbit.agent.domain.rules.is_adult"
    other = ("-    return age >= 18", "+    return age >= 19")
    assert make_key(function, other) != make_key(function, list_change_lines(ADULT_DIFF))


@pytest.mark.parametrize(
    "function",
    [
        "orbit.agent.domain.rules.is_adult",
        "orbit.agent.domain.background_findings.FindingsRead.choose_finding_names_carefully",
        "orbit." + "x" * 200,
        "Ω.Ω",
    ],
)
def test_keys_fit_the_findings_folder_s_contract(function: str) -> None:
    key = make_key(function, ("-a", "+b"))
    assert len(key) <= MAX_FINDING_KEY_CHARACTERS
    assert parse_finding_key(f"{key}.md") == key


def test_a_long_key_keeps_the_end_of_the_function_s_name_from_a_whole_part() -> None:
    function = "orbit.agent.domain.background_findings.FindingsRead.choose_finding_names_carefully"
    key = make_key(function, ("-a", "+b"))
    assert key.startswith("findings-findingsread-choose-finding-names-carefully-")


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (("-    return age >= 18", "+    return age > 18"), ">= became >"),
        (("-    return age >= 18", "+    return age >= 19"), "18 became 19"),
        (("-    return a and b", "+    return a or b"), "and became or"),
        (("-    x = f(a)", "+    x = None"), "f ( a ) became None"),
        (("-    return a", "+    return a"), "nothing became nothing"),
        (("-    a", "-    b", "+    c"), None),
        ((), None),
    ],
)
def test_a_one_line_change_is_worded_as_what_became_what(
    change: tuple[str, ...], words: str | None
) -> None:
    assert word_change(change) == words


def test_a_finding_s_title_names_the_function_and_the_change() -> None:
    assert word_title(make_candidate()) == "Untested: orbit.agent.domain.rules.is_adult >= became >"


def test_a_change_over_several_lines_is_titled_as_changed() -> None:
    candidate = Candidate(Mutant(ADULT_MUTANT, 0, 2), "k", "-a\n-b\n+c")
    assert word_title(candidate) == "Untested: orbit.agent.domain.rules.is_adult changed"


@pytest.mark.parametrize(
    ("output", "diff"),
    [(f"# {ADULT_MUTANT}: survived\n{ADULT_DIFF}\n", ADULT_DIFF), (ADULT_DIFF, ADULT_DIFF)],
)
def test_mutmut_s_show_heading_is_left_out_of_the_diff(output: str, diff: str) -> None:
    assert strip_show_heading(output) == diff


@pytest.mark.parametrize("runs", [1, 2])
def test_a_mutant_surviving_fewer_than_three_runs_is_not_reported(runs: int) -> None:
    candidate = make_candidate()
    progress = survive(Progress(), candidate, runs)
    assert pick_findings(progress, [candidate], FINGERPRINT) == ()
    assert list_reruns(progress, [candidate], FINGERPRINT) == (candidate,)


def test_a_mutant_surviving_three_runs_is_reported_and_not_run_again() -> None:
    candidate = make_candidate()
    progress = survive(Progress(), candidate, 3)
    assert pick_findings(progress, [candidate], FINGERPRINT) == (candidate,)
    assert list_reruns(progress, [candidate], FINGERPRINT) == ()


def test_a_reported_mutant_runs_again_once_at_a_new_fingerprint_and_is_reported_after() -> None:
    candidate = make_candidate()
    progress = survive(Progress(), candidate, 3)
    assert pick_findings(progress, [candidate], OTHER_FINGERPRINT) == ()
    assert list_reruns(progress, [candidate], OTHER_FINGERPRINT) == (candidate,)
    rerun = record_reruns(progress, frozenset({"adult"}), frozenset({"adult"}), OTHER_FINGERPRINT)
    assert rerun.survivors["adult"] == Survivor(
        path=RULES_PATH, runs=3, fingerprint=OTHER_FINGERPRINT
    )
    assert pick_findings(rerun, [candidate], OTHER_FINGERPRINT) == (candidate,)


def test_a_mutant_killed_on_a_rerun_is_forgotten() -> None:
    candidate = make_candidate()
    progress = survive(Progress(), candidate, 2)
    killed = record_reruns(progress, frozenset({"adult"}), frozenset(), FINGERPRINT)
    assert killed.survivors == {}


def test_a_first_survival_is_counted_once_however_often_it_is_seen() -> None:
    progress = record_first_runs(Progress(), RULES_PATH, frozenset({"adult"}), FINGERPRINT)
    again = record_first_runs(progress, RULES_PATH, frozenset({"adult"}), FINGERPRINT)
    assert again.survivors["adult"].runs == 1


def test_a_file_s_survivors_no_longer_surviving_are_dropped_but_not_another_file_s() -> None:
    other = Survivor(path="src/orbit/agent/domain/other.py", runs=2, fingerprint=FINGERPRINT)
    mine = Survivor(path=RULES_PATH, runs=2, fingerprint=FINGERPRINT)
    progress = Progress(survivors={"other": other, "gone": mine})
    recorded = record_first_runs(progress, RULES_PATH, frozenset({"new"}), FINGERPRINT)
    assert recorded.survivors == {
        "other": other,
        "new": Survivor(path=RULES_PATH, runs=1, fingerprint=FINGERPRINT),
    }


def test_a_survivor_unknown_to_the_progress_is_not_run_again() -> None:
    assert list_reruns(Progress(), [make_candidate()], FINGERPRINT) == ()


def test_two_survivors_on_one_line_give_one_finding_the_first_mutant() -> None:
    first = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_1", 2, "first")
    second = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_2", 2, "second")
    later = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_3", 5, "later")
    progress = Progress(
        survivors={
            key: Survivor(path=RULES_PATH, runs=3, fingerprint=FINGERPRINT)
            for key in ("first", "second", "later")
        }
    )
    assert pick_findings(progress, [second, later, first], FINGERPRINT) == (first, later)


def test_keeping_the_first_of_each_name_keeps_the_input_order() -> None:
    assert keep_first(["b1", "a1", "b2", "c1", "a2"], lambda each: each[0]) == ("b1", "a1", "c1")


def test_two_survivors_with_one_key_give_one_finding() -> None:
    first = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_1", 2, "same")
    second = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_2", 3, "same")
    progress = Progress(
        survivors={"same": Survivor(path=RULES_PATH, runs=3, fingerprint=FINGERPRINT)}
    )
    assert pick_findings(progress, [first, second], FINGERPRINT) == (first,)


def test_a_file_whose_fingerprint_changed_is_no_longer_done_but_keeps_its_survivors() -> None:
    survivor = Survivor(path=RULES_PATH, runs=3, fingerprint=FINGERPRINT)
    progress = Progress(
        done={RULES_PATH: FINGERPRINT, OTHER_PATH: FINGERPRINT},
        shown={
            RULES_PATH: ShownFile(fingerprint=FINGERPRINT, mutants={ADULT_MUTANT: ADULT_SHOWN}),
            OTHER_PATH: ShownFile(fingerprint=FINGERPRINT, mutants={ADULT_MUTANT: ADULT_SHOWN}),
        },
        survivors={"adult": survivor},
        findings={RULES_PATH: ("adult",)},
    )
    started = start_progress(progress, {RULES_PATH: OTHER_FINGERPRINT, OTHER_PATH: FINGERPRINT})
    assert started == Progress(
        done={OTHER_PATH: FINGERPRINT},
        shown={OTHER_PATH: progress.shown[OTHER_PATH]},
        survivors={"adult": survivor},
        findings={RULES_PATH: ("adult",)},
    )
    assert start_progress(progress, {RULES_PATH: FINGERPRINT, OTHER_PATH: FINGERPRINT}) == progress


def test_a_gone_file_s_survivors_and_findings_are_dropped_and_its_findings_listed() -> None:
    gone = "src/orbit/agent/domain/gone.py"
    progress = Progress(
        done={gone: FINGERPRINT},
        survivors={"old": Survivor(path=gone, runs=3, fingerprint=FINGERPRINT)},
        findings={gone: ("old",), RULES_PATH: ("adult",)},
    )
    assert start_progress(progress, {RULES_PATH: FINGERPRINT}) == Progress(
        findings={RULES_PATH: ("adult",)}
    )
    assert list_gone_findings(progress, [RULES_PATH]) == ("old",)


def test_a_finished_file_is_done_at_its_fingerprint_and_drops_its_shown_and_other_survivors() -> (
    None
):
    kept = Survivor(path=RULES_PATH, runs=1, fingerprint=FINGERPRINT)
    other = Survivor(path=OTHER_PATH, runs=1, fingerprint=FINGERPRINT)
    other_shown = ShownFile(fingerprint=FINGERPRINT)
    progress = Progress(
        done={OTHER_PATH: FINGERPRINT},
        shown={RULES_PATH: ShownFile(fingerprint=FINGERPRINT), OTHER_PATH: other_shown},
        survivors={"kept": kept, "dropped": kept, "other": other},
        findings={RULES_PATH: ("old", "kept")},
    )
    finished = finish_progress(progress, RULES_PATH, FINGERPRINT, ("kept",), frozenset({"kept"}))
    assert finished == Progress(
        done={OTHER_PATH: FINGERPRINT, RULES_PATH: FINGERPRINT},
        shown={OTHER_PATH: other_shown},
        survivors={"kept": kept, "other": other},
        findings={RULES_PATH: ("kept",)},
    )
    assert list_stale_findings(progress, RULES_PATH, ("kept",)) == ("old",)


def test_a_shown_survivor_is_found_at_its_file_s_fingerprint_only() -> None:
    progress = record_shown(Progress(), RULES_PATH, FINGERPRINT, make_candidate())
    assert find_shown(progress, RULES_PATH, FINGERPRINT, ADULT_MUTANT) == ADULT_SHOWN
    assert find_shown(progress, RULES_PATH, OTHER_FINGERPRINT, ADULT_MUTANT) is None
    assert find_shown(progress, OTHER_PATH, FINGERPRINT, ADULT_MUTANT) is None
    assert find_shown(progress, RULES_PATH, FINGERPRINT, "other") is None


def test_showing_at_a_new_fingerprint_forgets_the_mutants_shown_at_the_old_one() -> None:
    second = make_candidate(f"{RULES_MODULE}.x_is_adult__mutmut_2", 2, "second")
    first = record_shown(Progress(), RULES_PATH, FINGERPRINT, make_candidate())
    same = record_shown(first, RULES_PATH, FINGERPRINT, second)
    moved = record_shown(first, RULES_PATH, OTHER_FINGERPRINT, second)
    assert set(same.shown[RULES_PATH].mutants) == {ADULT_MUTANT, second.mutant.name}
    assert set(moved.shown[RULES_PATH].mutants) == {second.mutant.name}


def test_git_s_tree_gives_each_path_s_blob() -> None:
    tree = (
        "100644 blob aaa\tsrc/orbit/agent/domain/rules.py\0"
        "100644 blob bbb\ttests/test_rules.py\0"
        "100644 blob ccc\tweb/src/link/rules.cases.json\0"
    )
    assert parse_blobs(tree) == {
        RULES_PATH: "aaa",
        "tests/test_rules.py": "bbb",
        "web/src/link/rules.cases.json": "ccc",
    }


FINGERPRINT_TREE = replace(
    make_tree(
        {
            RULES_TEST: frozenset({RULES_MODULE, "tests.helpers"}),
            "tests.helpers": frozenset(),
            "tests.test_other": frozenset({"orbit.agent.domain.other"}),
            "tests.conftest": frozenset({"tests.fixtures", "orbit.agent.external.wiring"}),
            "tests.fixtures": frozenset({"orbit.agent.domain.fixed"}),
        }
    ),
    reads={
        RULES_TEST: ("web/src/link/*.cases.json",),
        "tests.helpers": ("tests/data/*.json",),
        "tests.test_other": ("docs/other.md",),
    },
)
FINGERPRINT_BLOBS = {
    RULES_PATH: "1",
    "tests/test_rules.py": "2",
    "tests/helpers.py": "3",
    "tests/test_other.py": "4",
    "src/orbit/agent/domain/other.py": "5",
    "tests/conftest.py": "6",
    "tests/fixtures.py": "7",
    "src/orbit/agent/external/wiring.py": "8",
    "src/orbit/agent/domain/fixed.py": "9",
    "web/src/link/rules.cases.json": "10",
    "web/src/link/rules.ts": "11",
    "tests/data/ages.json": "12",
    "docs/other.md": "13",
    "pyproject.toml": "14",
    "uv.lock": "15",
}


@pytest.mark.parametrize(
    ("path", "changes"),
    [
        (RULES_PATH, True),
        ("tests/test_rules.py", True),
        ("tests/helpers.py", True),
        ("tests/conftest.py", True),
        ("tests/fixtures.py", True),
        ("web/src/link/rules.cases.json", True),
        ("tests/data/ages.json", True),
        ("pyproject.toml", True),
        ("uv.lock", True),
        ("tests/test_other.py", False),
        ("src/orbit/agent/domain/other.py", False),
        ("src/orbit/agent/external/wiring.py", False),
        ("src/orbit/agent/domain/fixed.py", False),
        ("web/src/link/rules.ts", False),
        ("docs/other.md", False),
    ],
)
def test_a_file_s_fingerprint_changes_with_what_its_tests_reach_and_read_alone(
    path: str, changes: bool
) -> None:
    graph = build_graph(FINGERPRINT_TREE)
    before = fingerprint_file(graph, RULES_PATH, FINGERPRINT_BLOBS)
    after = fingerprint_file(graph, RULES_PATH, FINGERPRINT_BLOBS | {path: "changed"})
    assert (before != after) is changes


def test_a_file_s_fingerprint_covers_its_tests_conftest_s_helpers_read_data_and_project_files() -> (
    None
):
    graph = build_graph(FINGERPRINT_TREE)
    covered = list_fingerprinted_paths(
        graph, RULES_PATH, build_blob_index(graph, FINGERPRINT_BLOBS)
    )
    assert covered == {
        RULES_PATH,
        "tests/test_rules.py",
        "tests/helpers.py",
        "tests/conftest.py",
        "tests/fixtures.py",
        "web/src/link/rules.cases.json",
        "tests/data/ages.json",
        "pyproject.toml",
        "uv.lock",
    }


def test_a_package_s_init_is_covered_as_its_module() -> None:
    graph = build_graph(make_tree({RULES_TEST: frozenset({RULES_MODULE})}))
    blobs = {RULES_PATH: "1", "src/orbit/agent/domain/__init__.py": "2", "tests/__init__.py": "3"}
    covered = list_fingerprinted_paths(graph, RULES_PATH, build_blob_index(graph, blobs))
    assert covered == {RULES_PATH, "src/orbit/agent/domain/__init__.py", "tests/__init__.py"}


def test_a_project_file_change_gives_every_file_a_new_fingerprint() -> None:
    graph = build_graph(FINGERPRINT_TREE)
    paths = (RULES_PATH, "src/orbit/agent/domain/other.py", "src/orbit/agent/domain/untested.py")
    before = fingerprint_files(graph, paths, FINGERPRINT_BLOBS)
    for project_file in ("pyproject.toml", "uv.lock"):
        after = fingerprint_files(graph, paths, FINGERPRINT_BLOBS | {project_file: "changed"})
        assert all(before[path] != after[path] for path in paths)


def test_fingerprinting_files_together_gives_each_its_own_fingerprint() -> None:
    graph = build_graph(FINGERPRINT_TREE)
    other = "src/orbit/agent/domain/other.py"
    together = fingerprint_files(graph, (RULES_PATH, other), FINGERPRINT_BLOBS)
    assert together == {
        RULES_PATH: fingerprint_file(graph, RULES_PATH, FINGERPRINT_BLOBS),
        other: fingerprint_file(graph, other, FINGERPRINT_BLOBS),
    }
    assert together[RULES_PATH] != together[other]


def test_a_new_test_reaching_a_file_changes_its_fingerprint() -> None:
    graph = build_graph(FINGERPRINT_TREE)
    added = build_graph(
        make_tree({**FINGERPRINT_TREE.imports, "tests.test_more": frozenset({RULES_MODULE})})
    )
    blobs = FINGERPRINT_BLOBS | {"tests/test_more.py": "16"}
    assert fingerprint_file(graph, RULES_PATH, blobs) != fingerprint_file(added, RULES_PATH, blobs)


def test_a_finding_holds_the_title_the_change_the_tests_and_the_function() -> None:
    finding = Finding(make_candidate(), RULES_PATH, RULES.strip(), ("tests/test_rules.py",))
    assert word_finding(finding) == (
        "Untested: orbit.agent.domain.rules.is_adult >= became >\n\n"
        f"A mutant of `orbit.agent.domain.rules.is_adult`, in {RULES_PATH} at line 2, survived 3 "
        "runs of the tests that can reach it: no test checks what this change breaks.\n\n"
        f"The change:\n\n```diff\n{ADULT_DIFF}\n```\n\n"
        "The tests that ran:\n\n- tests/test_rules.py\n\n"
        f"The function:\n\n```python\n{RULES.strip()}\n```\n"
    )


def test_a_finding_without_its_function_s_source_leaves_it_out() -> None:
    finding = Finding(make_candidate(), RULES_PATH, None, ("tests/test_rules.py",))
    assert "The function" not in word_finding(finding)


def test_a_finding_lists_twenty_tests_and_counts_the_rest() -> None:
    tests = tuple(f"tests/test_{number:02}.py" for number in range(25))
    text = word_finding(Finding(make_candidate(), RULES_PATH, None, tests))
    assert "- tests/test_19.py\n- and 5 more" in text
    assert "tests/test_20.py" not in text


def test_a_finding_fits_the_findings_folder_s_size() -> None:
    source = "def is_adult(age: int) -> bool:\n" + "    pass\n" * 2000
    text = word_finding(Finding(make_candidate(), RULES_PATH, source, ("tests/test_rules.py",)))
    assert len(text.encode()) == MAX_FINDING_BYTES
    assert text.startswith("Untested: ")


def test_a_function_s_source_is_found_by_its_name_and_line() -> None:
    source = (
        "class Rule:\n"
        "    def check(self) -> bool:\n"
        "        return True\n"
        "\n"
        "\n"
        "async def check() -> bool:\n"
        "    return False\n"
    )
    found = find_function_source(source, "m.Rule.check", 3)
    assert found == "def check(self) -> bool:\n        return True"
    assert (
        find_function_source(source, "m.check", 7) == "async def check() -> bool:\n    return False"
    )
    assert find_function_source(source, "m.missing", 3) is None


@pytest.mark.parametrize(
    ("source", "has"),
    [(RULES, True), ("async def f() -> None: ...\n", True), ("X = 1\n", False), ("", False)],
)
def test_only_a_file_with_functions_has_mutants(source: str, has: bool) -> None:
    assert has_functions(source) is has


@pytest.mark.parametrize(
    ("result", "outcome"),
    [
        (TimedOut(), Stopped()),
        (Finished(0, "done"), Ran("done")),
        (
            Finished(1, "Failed to run clean test"),
            Broken("mutmut run exited 1.", "Failed to run clean test"),
        ),
        (Finished(-9, ""), Broken("mutmut run exited -9.", "")),
    ],
)
def test_mutmut_s_result_is_judged_by_its_exit(
    result: Finished | TimedOut, outcome: object
) -> None:
    assert judge_mutmut(result, "run") == outcome


@pytest.mark.parametrize(
    ("outcome", "unreached"),
    [
        (
            Broken("mutmut run exited 1.", "... could not find any test case for any mutant. ..."),
            True,
        ),
        (Broken("mutmut run exited 1.", "Failed to run clean test"), False),
        (Ran("could not find any test case for any mutant"), False),
        (Stopped(), False),
    ],
)
def test_mutmut_stopping_for_want_of_tests_is_told_apart(
    outcome: Ran | Stopped | Broken, unreached: bool
) -> None:
    assert is_unreached(outcome) is unreached


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        (RoundFinished(FINGERPRINT, 3), 0),
        (RoundMore(FINGERPRINT, 1, 3), 75),
        (Broken("mutmut run exited 1."), 1),
    ],
)
def test_the_round_exits_finished_more_or_broken(
    outcome: RoundFinished | RoundMore | Broken, code: int
) -> None:
    assert find_exit_code(outcome) == code


@pytest.mark.parametrize(
    ("outcome", "words"),
    [
        (RoundFinished(FINGERPRINT, 3), "Mutated all 3 Domain files at aaaaaaa."),
        (
            RoundMore(FINGERPRINT, 1, 3),
            "Time's up: 1 of 3 Domain files mutated at aaaaaaa; the next round carries on.",
        ),
        (
            Broken("Broken.", "\n".join(str(line) for line in range(30))),
            "Broken.\n" + "\n".join(str(line) for line in range(10, 30)),
        ),
        (Broken("Broken."), "Broken."),
    ],
)
def test_the_round_ends_saying_how_it_went(
    outcome: RoundFinished | RoundMore | Broken, words: str
) -> None:
    assert word_outcome(outcome) == words


@pytest.mark.parametrize(
    ("arguments", "kept"), [([], Path(KEPT_TARGET)), (["/tmp/kept"], Path("/tmp/kept"))]
)
def test_the_kept_folder_is_the_argument_or_the_container_s(
    arguments: list[str], kept: Path
) -> None:
    assert find_kept(arguments) == kept
