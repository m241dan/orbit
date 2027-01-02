import functools
import inspect
import itertools
import re
import tomllib
import typing
from collections.abc import Callable, Collection
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.background_findings import FINDINGS_FOLDER
from orbit.agent.domain.background_tests import (
    BACKGROUND_SECONDS_VARIABLE,
    FINISHED_EXIT,
    MORE_EXIT,
)
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import PUBLIC_REGISTRIES
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.roles import Role
from orbit.agent.domain.tools import (
    LIST_SCENARIOS,
    PROPOSE_SCENARIO,
    READ_SCENARIO,
    SAVE_SCENARIO,
)
from orbit.agent.external.built_in_roles import (
    RUN_COMMAND_FILE,
    read_built_in_roles,
    read_instruction_files,
    read_planner_depths,
    read_run_command_advice,
)
from orbit.agent.external.skill_files import SKILL_DIRECTORY, skill_names
from orbit.protocol import (
    ARBITER,
    BUILT_IN_ROLE_NAMES,
    FINDING_KINDS,
    HABITAT_BUILDER,
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    LESSONS_WRITER,
    OVERVIEW_WRITER,
    PINNED_ROLE_NAMES,
    PROVER,
    SCENARIO_WRITER,
    SUPER_LENS_REVIEWERS,
    PlannerDepth,
)
from tests import agent_fakes, habitat_path

FOLDER = files("orbit.agent.external") / "instructions"
READS = ["docs/configuration/roles.md", ".orbit/skills/**/*.md"]
ROLES_DOC = Path(__file__).parent.parent / "docs" / "configuration" / "roles.md"
PROJECT_SKILLS = Path(__file__).parent.parent / ".orbit" / "skills"
LESSONS_DOC = Path(__file__).parent.parent / "docs" / "reviews" / "lessons.md"
LESSONS_LIMIT = 9
NUMBER_WORDS = {
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
}
ORBIT_SKILL = PROJECT_SKILLS / "orbit" / "SKILL.md"
INSTRUCTION_FILES = {
    **{name: f"{name}.md" for name in PINNED_ROLE_NAMES},
    **dict.fromkeys(LENS_REVIEWERS, "lens-reviewer.md"),
    **dict.fromkeys(SUPER_LENS_REVIEWERS, "super-lens-reviewer.md"),
    **dict.fromkeys(KNOWLEDGE_REVIEWERS, "super-lens-reviewer.md"),
    PROVER: "prover.md",
    LESSONS_WRITER: "lessons-writer.md",
    OVERVIEW_WRITER: "overview-writer.md",
    HABITAT_BUILDER: "habitat-builder.md",
    SCENARIO_WRITER: "scenario-writer.md",
    ARBITER: "arbiter.md",
}
ROLES_TOML = (FOLDER / "roles.toml").read_text(encoding="utf-8")

REVIEW_TOOLS = ("get_task", "complete_task", "report_progress", "give_up", "suggest_task")
MERGE_PASS_TOOLS = (*REVIEW_TOOLS, "dismiss_finding")
KNOWLEDGE_LENS_TOOLS = ("get_task", "complete_task", "report_progress", "give_up", "report_finding")
LENS_TOOLS = (*KNOWLEDGE_LENS_TOOLS, "verify_finding")
LENS_FILE = "lens-reviewer.md"
SUPER_LENS_FILE = "super-lens-reviewer.md"
DEPTH_FILES: dict[PlannerDepth, str] = {
    "technical": "planner-technical.md",
    "behaviour": "planner-behaviour.md",
    "product": "planner-product.md",
    "auto": "planner-auto.md",
    "autonomous": "planner-autonomous.md",
}
REVIEWER_SKILLS = (
    "code-style",
    "security",
    "review-fit",
    "review-bugs",
    "review-tests",
    "review-logic",
    "review-security",
    "review-performance",
    "review-style",
    "review-drift",
    "review-scaling",
)
BUILT_IN_FIELDS: dict[str, dict[str, Any]] = {
    "coder": {
        "model": None,
        "tools": {
            "orbit": (
                "get_task",
                "complete_task",
                "run_check",
                "check_my_work",
                "report_progress",
                "give_up",
                "needs_habitat",
                "appeal_spec",
                "send_to_peer",
                "check_peer",
                "request_contract_change",
            ),
            "workspace": "shell",
            "web": True,
            "mcp": (),
        },
        "blocking_findings": False,
        "provable": False,
        "verify": True,
        "timeout_minutes": None,
        "lane": "work",
        "workspace": "worktree",
        "conversation": False,
        "merge": True,
        "enabled": True,
        "effort": None,
        "depth": None,
        "runtime": "claude",
        "consults": (),
        "consult_limit_per_hour": 6,
        "suggestions": "queued",
        "skills": ("code-style", "security"),
    },
    "reviewer": {
        "model": None,
        "tools": {"orbit": MERGE_PASS_TOOLS, "workspace": "read", "web": True, "mcp": ()},
        "blocking_findings": False,
        "provable": False,
        "verify": False,
        "timeout_minutes": None,
        "lane": "review",
        "workspace": "snapshot",
        "conversation": False,
        "merge": False,
        "enabled": True,
        "effort": None,
        "depth": None,
        "runtime": "claude",
        "consults": (),
        "consult_limit_per_hour": 6,
        "suggestions": "queued",
        "skills": REVIEWER_SKILLS,
    },
    "planner": {
        "model": None,
        "tools": {
            "orbit": (
                "propose_task",
                "propose_paired_task",
                "revise_contract",
                "answer_appeal",
                "report_progress",
                "save_report",
                "list_reports",
                "read_report",
                "list_tasks",
                "read_task",
                "propose_scenario",
                "run_background_tests",
            ),
            "workspace": "read",
            "web": True,
            "mcp": (),
        },
        "blocking_findings": False,
        "provable": False,
        "verify": False,
        "timeout_minutes": None,
        "lane": "planner",
        "workspace": "checkout",
        "conversation": True,
        "merge": False,
        "enabled": True,
        "effort": None,
        "depth": None,
        "runtime": "claude",
        "consults": ("experimenter",),
        "consult_limit_per_hour": 6,
        "suggestions": "queued",
        "skills": ("code-style",),
    },
    "experimenter": {
        "model": "sonnet",
        "tools": {
            "orbit": ("report_progress", "save_report", "list_reports", "read_report"),
            "workspace": "shell",
            "web": True,
            "mcp": (),
        },
        "blocking_findings": False,
        "provable": False,
        "verify": False,
        "timeout_minutes": 30,
        "lane": "experimenter",
        "workspace": "copy",
        "conversation": True,
        "merge": False,
        "enabled": True,
        "effort": None,
        "depth": None,
        "runtime": "claude",
        "consults": (),
        "consult_limit_per_hour": 6,
        "suggestions": "queued",
        "skills": (),
    },
}

LENS_SKILLS = {
    "fit-reviewer": ("code-style", "review-fit"),
    "bugs-reviewer": ("code-style", "review-bugs"),
    "tests-reviewer": ("code-style", "review-tests"),
    "logic-reviewer": ("code-style", "review-logic"),
    "security-reviewer": ("code-style", "security", "review-security"),
    "performance-reviewer": ("code-style", "review-performance"),
}

BLOCKING_LENSES = frozenset({"bugs-reviewer", "security-reviewer"})
PROVABLE_LENSES = frozenset(
    {"bugs-reviewer", "logic-reviewer", "security-reviewer", "tests-reviewer"}
)

BUILT_IN_FIELDS |= {
    name: BUILT_IN_FIELDS["reviewer"]
    | {
        "tools": {"orbit": LENS_TOOLS, "workspace": "read", "web": True, "mcp": ()},
        "skills": skills,
        "blocking_findings": name in BLOCKING_LENSES,
        "provable": name in PROVABLE_LENSES,
    }
    for name, skills in LENS_SKILLS.items()
}

SUPER_LENS_SKILLS = {
    "style-reviewer": ("code-style", "review-style"),
    "drift-reviewer": ("code-style", "review-drift"),
    "scaling-reviewer": ("code-style", "review-scaling"),
    "knowledge-reviewer": ("code-style", "review-knowledge"),
}

BUILT_IN_FIELDS |= {
    name: BUILT_IN_FIELDS["fit-reviewer"] | {"model": "opus", "skills": skills}
    for name, skills in SUPER_LENS_SKILLS.items()
}

BUILT_IN_FIELDS["knowledge-reviewer"] = BUILT_IN_FIELDS["knowledge-reviewer"] | {
    "tools": {"orbit": KNOWLEDGE_LENS_TOOLS, "workspace": "read", "web": True, "mcp": ()},
}

BUILT_IN_FIELDS["lessons-writer"] = BUILT_IN_FIELDS["reviewer"] | {
    "tools": {
        "orbit": (
            "get_task",
            "complete_task",
            "report_progress",
            "give_up",
            "list_findings",
            "suggest_task",
        ),
        "workspace": "shell",
        "web": False,
        "mcp": (),
    },
    "suggestions": "draft",
    "skills": ("code-style",),
}

BUILT_IN_FIELDS["overview-writer"] = BUILT_IN_FIELDS["coder"] | {
    "skills": ("code-style", "overview"),
    "tools": BUILT_IN_FIELDS["coder"]["tools"]
    | {"orbit": ("get_task", "complete_task", "run_check", "report_progress", "give_up")},
}

BUILT_IN_FIELDS["habitat-builder"] = BUILT_IN_FIELDS["coder"] | {
    "tools": {
        "orbit": ("get_task", "propose_habitat", "report_progress", "give_up"),
        "workspace": "write",
        "web": True,
        "mcp": (),
    },
    "verify": False,
    "lane": "habitat",
    "workspace": "copy",
    "merge": False,
}

BUILT_IN_FIELDS["scenario-writer"] = BUILT_IN_FIELDS["coder"] | {
    "tools": {
        "orbit": (
            "get_task",
            "complete_task",
            "report_progress",
            "give_up",
            "propose_scenario",
            "save_scenario",
            "list_scenarios",
            "read_scenario",
        ),
        "workspace": "shell",
        "web": False,
        "mcp": (),
    },
    "verify": False,
    "timeout_minutes": 60,
    "lane": "scenario",
    "workspace": "copy",
    "merge": False,
    "skills": ("code-style",),
}

BUILT_IN_FIELDS["arbiter"] = BUILT_IN_FIELDS["scenario-writer"] | {
    "tools": {
        "orbit": ("get_task", "report_progress", "give_up", "read_scenario", "judge_scenario"),
        "workspace": "shell",
        "web": False,
        "mcp": (),
    },
    "timeout_minutes": 30,
}

BUILT_IN_FIELDS["prover"] = BUILT_IN_FIELDS["reviewer"] | {
    "tools": {
        "orbit": (
            "get_task",
            "report_progress",
            "give_up",
            "attach_proof",
            "cannot_prove",
            "repair_proof",
            "refer_appeal",
        ),
        "workspace": "shell",
        "web": True,
        "mcp": (),
    },
    "timeout_minutes": 30,
    "workspace": "copy",
    "skills": ("code-style", "prove-finding"),
}


@functools.cache
def read_shipped_roles() -> dict[str, Role]:
    return read_built_in_roles()


def role_directory(tmp_path: Path, roles_toml: str, leave_out: Collection[str] = ()) -> Path:
    (tmp_path / "roles.toml").write_text(roles_toml, encoding="utf-8")
    for file in set(INSTRUCTION_FILES.values()) - set(leave_out):
        text = (FOLDER / file).read_text(encoding="utf-8")
        (tmp_path / file).write_text(text, encoding="utf-8")
    return tmp_path


def roles_doc_column(name: str, column: int) -> tuple[str, ...]:
    row = next(
        line
        for line in ROLES_DOC.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"| `{name}` |")
    )
    return tuple(re.findall(r"`([^`]+)`", row.split("|")[column]))


def test_there_is_one_markdown_file_per_role_but_the_lenses_and_one_each_kind_of_lens_shares() -> (
    None
):
    names = {entry.name for entry in FOLDER.iterdir() if entry.name.endswith(".md")}
    roles = {
        f"{name}.md"
        for name in (
            *PINNED_ROLE_NAMES,
            PROVER,
            LESSONS_WRITER,
            OVERVIEW_WRITER,
            HABITAT_BUILDER,
            SCENARIO_WRITER,
            ARBITER,
        )
    }
    told = {LENS_FILE, SUPER_LENS_FILE, "run-command.md"}
    assert names == roles | told | set(DEPTH_FILES.values())


def test_each_built_in_role_is_told_its_file() -> None:
    roles = read_shipped_roles()
    assert tuple(roles) == BUILT_IN_ROLE_NAMES
    for name, role in roles.items():
        text = (FOLDER / INSTRUCTION_FILES[name]).read_text(encoding="utf-8")
        assert role.instructions == text.strip()


def test_roles_toml_ships_in_the_package_naming_each_roles_markdown_file() -> None:
    tables = tomllib.loads(ROLES_TOML)["roles"]
    assert set(tables) == set(BUILT_IN_ROLE_NAMES)
    for name, table in tables.items():
        assert table["instructions"] == INSTRUCTION_FILES[name]


def test_roles_toml_sets_each_roles_lane_workspace_conversation_merging_and_enabling() -> None:
    for name, table in tomllib.loads(ROLES_TOML)["roles"].items():
        assert {"lane", "workspace", "conversation", "merge", "enabled"} <= set(table), name


@pytest.mark.parametrize("name", BUILT_IN_ROLE_NAMES)
def test_each_built_in_role_has_its_fields(name: str) -> None:
    role = read_shipped_roles()[name]
    assert role.model_dump(exclude={"instructions"}) == BUILT_IN_FIELDS[name]


def test_exactly_the_bugs_logic_security_and_tests_reviewers_are_provable() -> None:
    provable = {name for name, role in read_shipped_roles().items() if role.provable}
    assert provable == PROVABLE_LENSES


def test_the_built_in_roles_are_read_from_the_directory_given(tmp_path: Path) -> None:
    roles_toml = ROLES_TOML.replace('model = "opus"', 'model = "haiku"')
    roles = read_built_in_roles(role_directory(tmp_path, roles_toml))
    assert roles["drift-reviewer"].model == "haiku"
    assert roles["coder"] == read_shipped_roles()["coder"]


def test_each_built_in_roles_instructions_are_in_the_file_roles_toml_names() -> None:
    assert read_instruction_files() == INSTRUCTION_FILES


def test_the_instructions_files_are_read_from_the_directory_given(tmp_path: Path) -> None:
    roles_toml = ROLES_TOML.replace('"coder.md"', '"coding.md"')
    files = read_instruction_files(role_directory(tmp_path, roles_toml))
    assert (files["coder"], files["reviewer"]) == ("coding.md", "reviewer.md")


def test_an_unknown_field_in_a_role_raises_config_error_naming_it(tmp_path: Path) -> None:
    roles_toml = ROLES_TOML.replace("[roles.planner]\n", "[roles.planner]\ncolour = 'blue'\n")
    directory = role_directory(tmp_path, roles_toml)
    roles_file = re.escape(str(directory / "roles.toml"))
    with pytest.raises(ConfigError, match=f"^{roles_file}: roles\\.planner\\.colour: "):
        read_built_in_roles(directory)


def test_a_missing_markdown_file_raises_config_error_naming_it(tmp_path: Path) -> None:
    directory = role_directory(tmp_path, ROLES_TOML, leave_out={"reviewer.md"})
    markdown_file = re.escape(str(directory / "reviewer.md"))
    with pytest.raises(ConfigError, match=f"^{markdown_file}: "):
        read_built_in_roles(directory)


@pytest.mark.parametrize("roles_toml", [None, "[roles\n", "roles = 'coder'\n"])
def test_a_missing_or_malformed_roles_toml_raises_config_error_naming_it(
    tmp_path: Path, roles_toml: str | None
) -> None:
    if roles_toml is not None:
        (tmp_path / "roles.toml").write_text(roles_toml, encoding="utf-8")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(tmp_path / 'roles.toml'))}: "):
        read_built_in_roles(tmp_path)


def test_each_of_the_planners_depths_is_the_text_of_its_file() -> None:
    depths = read_planner_depths()
    assert tuple(depths) == tuple(DEPTH_FILES)
    for depth, file in DEPTH_FILES.items():
        assert depths[depth] == (FOLDER / file).read_text(encoding="utf-8").strip()
        assert depths[depth].startswith(f"## Depth: {depth}\n\n")


def test_the_behaviour_depth_asks_as_the_planner_does_today() -> None:
    assert read_planner_depths()["behaviour"] == (
        "## Depth: behaviour\n\nThe user has chosen behaviour depth: interrogate as above."
    )


def test_the_autonomous_depth_asks_nothing_and_proposes_in_the_same_turn() -> None:
    autonomous = read_planner_depths()["autonomous"]
    assert "Ask no questions and wait for no confirmation." in autonomous
    assert "propose the tasks in the same turn" in autonomous
    assert "End with one line listing the decisions you made." in autonomous


def test_the_auto_depth_asks_only_for_the_definition_of_done_and_plans_in_phases() -> None:
    auto = read_planner_depths()["auto"]
    words = " ".join(auto.split())
    assert auto.startswith("## Depth: auto")
    assert "ask exactly one question first. That question is the definition of done" in words
    assert "Then ask nothing more." in words
    assert "propose the tasks in the same turn" in words
    assert "plan it in phases" in words
    assert "`finish_goal`" in words
    assert "End each turn with one line listing the decisions you made." in words


def test_the_planners_depths_are_read_from_the_directory_given(tmp_path: Path) -> None:
    for depth, file in DEPTH_FILES.items():
        (tmp_path / file).write_text(f"Ask at {depth} depth.\n", encoding="utf-8")
    assert read_planner_depths(tmp_path)["product"] == "Ask at product depth."


RUN_COMMAND_ADVICE = (
    "Run the tests, the project's tools and git with `run_command`.",
    "What a command starts ends with it, so start a server and use it in the same command.",
    "Only the project folder and `/tmp` are kept between commands",
    "Gather what you need in one command: several files' line ranges, a search over the tree with"
    " its context (`grep -rn`, or `rg` where the image has it), a listing.",
    "Make the same change in many places, such as a rename, an import path or a repeated line, as"
    " one scripted edit in one command",
    "Then look at the diff: `git diff --stat`, then the parts that matter.",
    "Use your own edit tool for a single, careful change, your own read tool for a file you'll"
    " edit, and your own search tool for a single quick lookup.",
)


@pytest.mark.parametrize("advice", RUN_COMMAND_ADVICE)
def test_the_run_command_advice_says_how_to_work_and_batch_without_a_shell(advice: str) -> None:
    assert advice in " ".join(read_run_command_advice().split())


def test_the_run_command_advice_is_read_from_the_directory_given(tmp_path: Path) -> None:
    (tmp_path / "run-command.md").write_text("Run with run_command.\n", encoding="utf-8")
    assert read_run_command_advice(tmp_path) == "Run with run_command."


def test_missing_run_command_advice_raises_config_error_naming_its_file(tmp_path: Path) -> None:
    missing = re.escape(str(tmp_path / "run-command.md"))
    with pytest.raises(ConfigError, match=f"^{missing}: "):
        read_run_command_advice(tmp_path)


def test_a_missing_depth_file_raises_config_error_naming_it(tmp_path: Path) -> None:
    (tmp_path / "planner-technical.md").write_text("Technical.", encoding="utf-8")
    missing = re.escape(str(tmp_path / "planner-behaviour.md"))
    with pytest.raises(ConfigError, match=f"^{missing}: "):
        read_planner_depths(tmp_path)


@pytest.mark.parametrize("file", [LENS_FILE, SUPER_LENS_FILE])
@pytest.mark.parametrize("kind", FINDING_KINDS)
def test_each_lens_reviewers_instructions_list_each_kind_of_finding(file: str, kind: str) -> None:
    assert f"- `{kind}`: " in (FOLDER / file).read_text(encoding="utf-8")


def test_the_coder_leaves_committing_to_orbit() -> None:
    assert "nothing staged or committed" in read_shipped_roles()["coder"].instructions


def test_the_overview_writer_reads_the_skill_first_and_passes_its_checker_before_completing() -> (
    None
):
    text = read_shipped_roles()[OVERVIEW_WRITER].instructions
    assert "`docs/overview.html`" in text
    assert "nothing staged or committed" in text
    assert text.index("Read the `overview` skill first") < text.index("Pass the skill's checker")
    assert "before you call `complete_task`" in text
    assert "any fallback or placeholder you used" in text


def test_the_scenario_writer_writes_exactly_the_late_lines_its_task_lists() -> None:
    text = " ".join(read_shipped_roles()[SCENARIO_WRITER].instructions.split())
    assert "## Writing late scenario lines" in text
    assert "`Write hidden scenarios S<id>, …`" in text
    assert "Write and save exactly the lines it lists" in text
    assert "the tasks it lists are those lines' needs" in text
    assert "Call `give_up` only when no scenario your task names can be written" in text
    assert "of the phase" not in text
    assert "the phase your task names" not in text


def test_the_scenario_writer_starts_a_proofs_scenario_with_other_values_and_no_hidden_variant() -> (
    None
):
    text = " ".join(read_shipped_roles()[SCENARIO_WRITER].instructions.split())
    assert "`Start a hidden scenario from finding <finding>`" in text
    assert "uses different values from it, drawn from `ORBIT_SCENARIO_SEED`" in text
    assert "The proof's hidden variant isn't yours to see" in text
    assert "you don't look for it or ask for it" in text


LESSONS_WRITER_RULES = (
    "`list_findings(since=<that commit>)`",
    "read only the findings on the latest 50 commits",
    "List their full hashes by running `git log -50 --format=%H`",
    "When a lesson landed, by running `git log --format='%h %s' -S '<the lesson's kind>'",
    "An entry is in the window when its 7-character commit is a prefix of one of them",
    "skip the entries outside it",
    "stop once a whole page has entries naming a commit and none of them is in the window",
    "A page of only `—` entries never ends the scan",
    "findings of three or more different tasks",
    "within the 20 commits after the lesson landed",
    "only when the list is full and a new, more useful lesson needs its place",
    "when an automatic check now catches its mistake",
    "when it's no longer true of the code",
    "Never suggest removing a lesson because its kind has had no findings for a number of commits",
    "few findings may mean the lesson is working",
    "the counts of its kind's findings from before and after the lesson landed",
    "as the scan in `tests/test_contracts.py` turns the parameter limit into a test",
    "The skill holds at most nine lessons.",
    "Suggest nothing when nothing repeats",
)


@pytest.mark.parametrize("rule", LESSONS_WRITER_RULES)
def test_the_lessons_writer_is_told_each_of_its_rules(rule: str) -> None:
    text = " ".join(read_shipped_roles()[LESSONS_WRITER].instructions.split())
    assert rule in text


def test_the_projects_lessons_stay_within_the_lessons_writers_limit() -> None:
    skill = (PROJECT_SKILLS / "lessons" / "SKILL.md").read_text()
    lessons = re.findall(r"^\d+\. \*\*.*$", skill, flags=re.MULTILINE)
    assert 0 < len(lessons) <= LESSONS_LIMIT


def test_the_lessons_writer_and_its_concept_state_the_lessons_limit() -> None:
    texts = (read_shipped_roles()[LESSONS_WRITER].instructions, LESSONS_DOC.read_text())
    stated_limits = [
        re.findall(r"holds at most (\w+) lessons", " ".join(text.split())) for text in texts
    ]
    assert stated_limits == [[NUMBER_WORDS[LESSONS_LIMIT]]] * len(texts)


def test_the_review_roles_and_planner_read_but_leave_changes_to_the_coder() -> None:
    roles = read_shipped_roles()
    for name in ("reviewer", "style-reviewer", "planner"):
        assert "read and search the code" in roles[name].instructions


def test_the_roles_doc_lists_each_built_in_roles_tools() -> None:
    for name, role in read_shipped_roles().items():
        assert roles_doc_column(name, 2) == role.tools.orbit, name


def test_the_roles_doc_lists_each_built_in_roles_workspace_level() -> None:
    for name, role in read_shipped_roles().items():
        assert roles_doc_column(name, 4)[-1] == role.workspace_level, name
        assert role.web == (name not in {LESSONS_WRITER, SCENARIO_WRITER, ARBITER}), name


def test_the_roles_doc_lists_each_built_in_roles_skills() -> None:
    for name, role in read_shipped_roles().items():
        assert roles_doc_column(name, 5) == role.skills, name


def test_each_built_in_roles_skills_are_skills_orbit_ships() -> None:
    shipped = set(skill_names())
    for name, role in read_shipped_roles().items():
        assert set(role.skills) <= shipped, name


PLANNER_ASKS_BEFORE_PROPOSING = (
    "Before posting the requirements, read the code each likely task touches and walk each task"
    " as its coder would: the states it passes through, what happens before and after it, what"
    " fails and what a test would pin down. Any behaviour a prompt would have to state that no"
    " answer settles is still open: ask it in a last round.",
    "Mark a requirement as following only when it follows from an answer, an earlier record or"
    " the code.",
    "A prompt carries only confirmed decisions, including those under Decided for you, and facts"
    " from the code. An implementation detail that turns up while writing one is yours: settle"
    " it, and name it in the line that closes your proposals. Something users would see or rely"
    " on that turns up goes back to the user as a question before anything is proposed.",
    "Check that no prompt's Keep forbids what its Done requires.",
    "A task that would change most of a layer's files at once is too big: split it into steps"
    " that each leave the checks passing.",
)


def planner_text() -> str:
    return " ".join(read_shipped_roles()["planner"].instructions.split())


def test_the_planner_asks_every_open_choice_before_proposing() -> None:
    text = planner_text()
    for passage in PLANNER_ASKS_BEFORE_PROPOSING:
        assert passage in text, passage


PLANNER_DECIDES_IMPLEMENTATION = (
    "Facts are your job, behaviour is the user's to decide, and the implementation is yours. Look"
    " up anything the code or the web can answer. Put to the user what users see or rely on:"
    " behaviour, edge cases, what happens on failure, interactions with existing features, stored"
    " data, and scope, including any new dependency; ask, too, about implementation that is hard"
    " to undo: a stored format or migration, a wire or protocol change, a public API. Decide the"
    " rest yourself, following the project's guidance and skills: where code goes, its structure"
    " and names, how the work splits into tasks, and user-visible wording.",
    "- **Wording**: user-visible names, keys, flags and messages, which you choose.",
    "Once a behaviour is settled, put its edge cases and their outcomes in a round of their own: a"
    " numbered table of `Given … → outcome` rows, each with the outcome you propose, which the"
    " user accepts whole or overrides by row number. An edge case with two plausible outcomes and"
    " no obvious one is a full question instead.",
    "An implementation detail that no answer settles is yours to decide.",
    "A fully specified goal has an empty frontier: say so. Once the frontier is empty, post in one"
    " message the requirements, a numbered list of one-line decisions, each ending with the"
    ' options rejected and why in a clause ("over B: <trade-off>"); **Decided for you**, the'
    " choices you made yourself, numbered on from the requirements and in the same form; and the"
    " outline. Mark a requirement as following only when it follows from an answer, an earlier"
    " record or the code. Wait for the user to confirm; when they change something, post the"
    " revised whole.",
    "When the user asks for changes, post the whole revised message. Propose once the user agrees.",
)
PLANNER_RETIRED_PHRASES = (
    "put every choice to the user",
    "a choice of your own is a question",
    "never settle it in a draft",
    "post the whole revised outline",
)


def test_the_planner_asks_about_behaviour_and_decides_the_implementation() -> None:
    text = planner_text()
    for passage in PLANNER_DECIDES_IMPLEMENTATION:
        assert passage in text, passage


def test_the_planner_no_longer_puts_every_choice_to_the_user() -> None:
    text = planner_text()
    for phrase in PLANNER_RETIRED_PHRASES:
        assert phrase not in text, phrase


PLANNER_CONSULTS = (
    "When a fact can only be found by running code, such as how a library behaves, consult a"
    " role you may consult with `consult`, saying in the same message what you're finding out"
    " and why, and carry on with what you can meanwhile; use the reply when it arrives. Ask the"
    " user instead only for facts about their own machine or accounts beyond the consultant's"
    " copy. Save a report with `save_report` when a finding will matter beyond this"
    " conversation."
)


def test_the_planner_consults_rather_than_asking_the_user_to_run_code() -> None:
    text = planner_text()
    assert PLANNER_CONSULTS in text
    assert "ask the user to run it and paste the output" not in text


def test_the_experimenter_answers_from_a_throwaway_copy() -> None:
    text = " ".join(read_shipped_roles()["experimenter"].instructions.split())
    for passage in (
        "throwaway copy of the project that is never merged",
        "change nothing beyond what that needs",
        "your last message is what the asker receives",
        "save a report with `save_report`",
    ):
        assert passage in text, passage


def test_the_planner_walks_each_task_before_declaring_the_frontier_empty() -> None:
    text = planner_text()
    walk = text.index(PLANNER_ASKS_BEFORE_PROPOSING[0])
    assert text.index("## 1. Interrogate") < walk
    assert walk < text.index("A fully specified goal has an empty frontier")


def test_the_planner_keeps_its_own_choices_out_of_prompts_while_proposing() -> None:
    text = planner_text()
    carries = text.index(PLANNER_ASKS_BEFORE_PROPOSING[2])
    assert text.index("## 3. Propose") < carries < text.index("Proposals are drafts")


def find_prompt_part(text: str, part: str) -> str:
    propose = text[text.index("## 3. Propose") :]
    bullet = re.search(
        rf"- \*\*{part}\*\*: .*?(?= - \*\*(?:Where|Change|Keep|Done)\*\*:| Give each task)", propose
    )
    assert bullet is not None, part
    return bullet.group()


PLANNER_PROMPT_PARTS = {
    "Where": (
        "List every user of a rule the task changes, each reader, caller and concept found by"
        " searching the code, and ask the coder to confirm the list and change each one.",
    ),
    "Change": (
        "Name the layer that owns each new rule, from the project's map of code types.",
        "For each path the task adds or changes that runs often, such as on every event, every"
        " agent turn, every draw or every run's results, say how often it runs and over how many"
        " items at the most (workspaces, tasks on a board, scenarios up to `MAX_LIVE_SCENARIOS`),"
        " and that its work stays in proportion to what changed: only the workspaces or items an"
        " event names, lookups by key, and one store call per batch.",
    ),
    "Done": (
        "Add a row for each failure path that applies: refusal, failure partway, cancel, restart,"
        " and a second call at once, each with its outcome.",
        "Add a row for each setting or part the task wires in, in the form 'setting X, given a"
        " non-default value, reaches Y'.",
        "Add a row for each such path: a benchmark at its largest size, in the project's"
        " benchmark set (`benchmarks/`, `web/bench/`), beside the existing one for that path when"
        " there is one.",
    ),
}


@pytest.mark.parametrize("part", PLANNER_PROMPT_PARTS)
def test_the_planners_prompts_name_users_layers_failure_paths_and_wiring(part: str) -> None:
    bullet = find_prompt_part(planner_text(), part)
    for passage in PLANNER_PROMPT_PARTS[part]:
        assert passage in bullet, passage


PLANNER_GIVES_SKILLS = (
    "Give each task the skills its coder needs with propose_task's `skills`, chosen from the"
    " catalogue under Skills you can give tasks: the language skill for the code it changes, the"
    " kind skill for what it changes (such as `application`), and the project's own skills that"
    " bear on it. The coder's role brings its own skills, so name only what the task adds. Orbit"
    " passes the list on as it is, and reviews and follow-up tasks inherit it."
)


def test_the_planner_gives_each_task_the_skills_its_coder_needs() -> None:
    text = planner_text()
    gives = text.index(PLANNER_GIVES_SKILLS)
    done = text.index("the coder chooses test names and files to match the project's style.")
    assert done < gives < text.index("Write each prompt against the code")


PLANNER_FIXES_DRAFTS = (
    "Proposals are drafts the user accepts, edits or removes on the task list. Until the user"
    " accepts one, you can fix it: `edit_draft`, `move_draft` and `remove_draft` change your own"
    " drafts, and `list_drafts` and `read_draft` show them as they stand. Once accepted or edited"
    " by the user, a draft is theirs; take the user's words as the truth about what it says. When"
    " you find a mistake in a draft, or the user changes their mind about one, fix the draft"
    " rather than asking the user to. For one the user has accepted, name it to remove and"
    " propose its replacement."
)


def test_the_planner_fixes_its_own_drafts_until_the_user_accepts_them() -> None:
    text = planner_text()
    assert PLANNER_FIXES_DRAFTS in text
    assert "you can't change or remove them" not in text


PLANNER_READS_THE_TASK_LIST = (
    "You can read the whole task list with `list_tasks` and `read_task`: every task, queued,"
    " running or landed, whoever added it, and each one's full prompt. Check it before planning,"
    " so you don't propose work that's already queued or landed, and when the user asks where"
    " things stand. Tasks the user has accepted stay theirs; these tools only read."
)


def test_the_planner_reads_the_task_list_before_planning_right_after_its_drafts() -> None:
    text = planner_text()
    reads = text.index(PLANNER_READS_THE_TASK_LIST)
    assert text.index(PLANNER_FIXES_DRAFTS) < reads < text.index("## Setting up verification")


PLANNER_SETS_UP_VERIFICATION = (
    "## Setting up verification",
    "`.orbit/config.toml`'s `[verification]`, `[setup]` and `[triggers]`",
    "or the orbit note says none are configured",
    "CI workflows, `.pre-commit-config.yaml`, `pyproject.toml`, `package.json` scripts, the"
    " Makefile",
    "the Suggested checks in the `checks.md` of the language skills that fit the project",
    "one program and its arguments, with no shell",
    "check mode",
    "quick ones first",
    "machine line orbit gives you with the steps",
    "task checks",
    "named sets",
    '`on = "commits"`',
    '`on = "manual"`',
    "`holds_merges`",
    "`set_finished` trigger",
    "installing from the lock file",
    "`cpp`'s `build.md`",
    "when the task that changes `.orbit/config.toml` lands",
    "orbit's `docs/verification/steps.md` concept has their format",
)


def test_the_planner_sets_up_verification_from_the_projects_checks_and_checks_md() -> None:
    text = planner_text()
    for passage in PLANNER_SETS_UP_VERIFICATION:
        assert passage in text, passage
    assert "propose_checks" not in text
    assert "ask the experimenter how many CPUs" not in text
    assert "such as mutation testing" not in text


PLANNER_ADDS_BACKGROUND_SETS = (
    "**Background sets**",
    "Suggest the kinds the project's language skill lists in its `checks.md`",
    "`[verification.sets.<name>] background = false`, no trigger running it",
    "mutation testing to `tests-reviewer` and fuzzing and sanitizers to `bugs-reviewer`",
    '`guards = ["suggestions-pending"]`',
    "Set one to `background = true` only when the person asks for it to stay on",
    "never switch one on otherwise",
    "call `run_background_tests` with the set names and the hours, 8 unless they say and 0 to"
    " stop, instead of changing the config",
    "tell the person the reason it gives",
    "A set no trigger runs never runs, unless it's a background set.",
)

PLANNER_TEACHES_THE_BACKGROUND_CONTRACT = (
    f"`{BACKGROUND_SECONDS_VARIABLE}`",
    f"`{KEPT_TARGET}`",
    f"`{KEPT_TARGET}/{FINDINGS_FOLDER}/<key>.md`",
    f"exits {FINISHED_EXIT} when finished and {MORE_EXIT} when it has more to do",
)


def test_the_planner_adds_background_sets_switched_off_and_asks_for_runs_with_its_tool() -> None:
    text = planner_text()
    for passage in PLANNER_ADDS_BACKGROUND_SETS:
        assert passage in text, passage


def test_the_planner_teaches_the_background_contract_the_runtime_holds() -> None:
    text = planner_text()
    for passage in PLANNER_TEACHES_THE_BACKGROUND_CONTRACT:
        assert passage in text, passage


def test_the_planner_sets_up_verification_after_proposing() -> None:
    text = planner_text()
    assert text.index("Proposals are drafts") < text.index("## Setting up verification")


PLANNER_WRITES_THE_BUNDLE = (
    "Read the project's docs bundle before the code: the concepts the goal touches, not the"
    " whole README.",
    "ask in that round whether to convert them into the bundle or build the bundle beside them.",
    "- **Where**: `docs/plans/`.",
    "a five-digit number one above the highest numbered file in `docs/plans/`",
    "- **Front matter**: `type: plan`, `title`, `status: in-progress` and `date`",
    "the same task adds the record to `docs/plans/index.md` and a line to `docs/log.md`,"
    " creating either when it's missing.",
    "- **Status**: the plan's last task's prompt sets the record's `status: done`; when the plan"
    " is replaced, the replacement plan's last task does.",
    "the first replacement task also updates its decisions and plan. No task other than the first"
    " and the last touches the record, but one changing the declared interface, which updates"
    " that section.",
    "Each task's **Change** names the concepts it must update",
    "When the project has no `docs/index.md`, the plan opens, after its record, with bootstrap"
    " tasks: a survey of the code naming its areas; one task per area writing that area's"
    " concepts from the code, each with `covers`, and its `index.md`; then the root `index.md`"
    " linking the areas and the plans index.",
    "The record's task has already created `docs/log.md`, so no bootstrap task creates it.",
    "With no code yet, the bootstrap is only the root `index.md`.",
    "the plan's record first, as `Plan: docs/plans/<file>`",
    "an `okflint validate` step",
    "an `okf-base.yaml` manifest at the root",
)
PLANNER_RETIRED_RECORD_PHRASES = (
    "where the project keeps such records, or else `docs/`",
    "Read the code the goal touches. Open with",
    "and the plan's last task's prompt sets its `status: done`; no other task touches it",
    "then the root `index.md` linking the areas, and `docs/log.md`.",
    "the bootstrap is only the root `index.md` and `docs/log.md`.",
    "`docs/index.md`, then the concepts of the areas the goal touches",
)


def test_the_planner_writes_its_records_and_bootstraps_concepts_in_the_docs_bundle() -> None:
    text = planner_text()
    for passage in PLANNER_WRITES_THE_BUNDLE:
        assert passage in text, passage
    for phrase in PLANNER_RETIRED_RECORD_PHRASES:
        assert phrase not in text, phrase


def test_the_planner_suggests_okflint_among_the_verification_steps() -> None:
    text = planner_text()
    assert text.index("## Setting up verification") < text.index("`okflint validate`")


LENS_REVIEWER_REPORTS_FINDINGS = (
    "Read the code around the diff as well as the diff itself, so you judge each line in"
    " context: what looks odd on its own may be the project's convention.",
    "A task made for a plan opens its prompt with `Plan: <path>`, the plan's record: a"
    " requirements doc saying why the change was wanted and what was decided. Read it.",
    "Only the fit lens reads the concepts in the project's docs bundle whose `covers` include"
    " the changed code, rather than the README: they say what the code is meant to do now.",
    "Every other lens reads a concept only when a finding depends on what the code is meant to do.",
    "Look only through your `review-*` lens skill.",
    "Report each problem worth fixing with `report_finding`:",
    "**body**: where it is (file and function or line), the input or scenario that shows it, and"
    " why it matters.",
    "**severity**: `blocking` only when your lens skill says such a finding blocks merges",
    "Drop a finding that a queued task or a commit landed since already covers.",
    "Don't file tasks: you report findings, and the merge pass files them.",
    "a lens that finds nothing reports nothing",
    "Then call `complete_task` with one line giving how many findings you reported and how many"
    ' of them block, such as "2 findings, 1 blocking", "1 finding" or "Clean".',
    "Give each one a verdict with `verify_finding`: its id, `resolved` or `unresolved`, and a"
    " note saying why.",
    "Judge the fix, not the proof: a passing proof shows only that the case it tests is handled.",
    "Ask whether the fix removes the root cause the finding named rather than the one case the"
    " proof tests, whether it breaks the code near it, and whether it is what the finding asked"
    " for.",
)
MERGE_PASS_FILES_AND_DISMISSES = (
    "Your task hands you the findings of one review's lenses.",
    "Check each finding against the code",
    "Drop a finding that a queued task or a commit landed since already covers",
    "Group related findings into one task: problems in the same function or file, or a bug"
    " together with the test that would have caught it, even when different lenses reported"
    " them.",
    "Rank the tasks by severity and file the most severe within your cap. For each, call"
    " `suggest_task` with:",
    "Read it when a finding touches it, and the concepts in the project's docs bundle whose"
    " `covers` include the code it names, rather than the README.",
    "it quotes each reviewed commit's message under `Reviewed commit <id>:`; the message's body"
    " is the prompt the coder was given, so you know what was asked. A super review or a set"
    " report reviews no task's commit, so its task quotes none.",
    "**Where**: the `Plan: <path>` line of the reviewed commit's message when it has one, then"
    " the files and functions involved, and the concepts that describe them.",
    "**Change**: what to do, with the input or scenario that shows the problem.",
    "**Keep**: what must stay as it is.",
    "**Done**: the behaviours tests must pin down.",
    "**findings**: the ids of the findings the task covers, the main one first.",
    "**severity**: `blocking` only for a blocking finding that holds up once checked",
    "Confirm how a framework behaves before asking for a test that must fail without the fix, and"
    " write Done items that can all hold at once.",
    "Dismiss every finding you don't file with `dismiss_finding` and a short reason, such as"
    " `over the cap`, `covered by task 12` or `doesn't hold: <why>`.",
    "Then call `complete_task` with one line giving how many tasks you filed from how many"
    ' findings, and how many you dismissed, such as "3 tasks from 5 findings, 2 dismissed".',
)
REVIEWER_RETIRED_PHRASES = (
    "**Clarity**",
    "Clarity improvements join a task",
    "Until orbit can hold merges",
    "Look at the change through every lens you were given",
)


def reviewer_text() -> str:
    return " ".join(read_shipped_roles()["reviewer"].instructions.split())


@pytest.mark.parametrize("name", LENS_REVIEWERS)
def test_each_lens_reviewer_reports_findings_through_its_one_lens(name: str) -> None:
    text = role_text(name)
    for passage in LENS_REVIEWER_REPORTS_FINDINGS:
        assert passage in text, passage


def test_the_reviewer_as_merge_pass_files_the_findings_that_hold_and_dismisses_the_rest() -> None:
    text = reviewer_text()
    for passage in MERGE_PASS_FILES_AND_DISMISSES:
        assert passage in text, passage


def test_the_reviewer_no_longer_has_a_built_in_clarity_lens() -> None:
    text = reviewer_text()
    for phrase in REVIEWER_RETIRED_PHRASES:
        assert phrase not in text, phrase


CASE_ROWS = (
    ("Held or stacked", "the work waits behind a merge hold, or sits on work that does."),
    (
        "Fix chain",
        "a fix, or a fix of that fix, carries on from the work, also after the first task is"
        " removed from the board.",
    ),
    (
        "Base moved",
        'the base branch changes before the work lands. Everywhere the prompt says "base", it'
        " names the commit it means.",
    ),
    (
        "Stopped at a wait",
        "the run is killed or cancelled, or Orbit restarts, at each point where the task waits.",
    ),
    ("Never comes", "what the task waits for never arrives, or the task is removed first."),
    (
        "Another user",
        "a second Orbit on the same machine, an older runner or app, a conversational role, or a"
        " workspace with the setting off.",
    ),
    ("Untrusted text", "the task reads something an agent wrote before anyone reviewed it."),
)

PLANNER_CHECKS_THE_CASE_TABLE = (
    'Before proposing, look up the concept behind each row, and reread every "every", "only"'
    ' and "never" in the task against the table.',
    "When a row contradicts a decision, change the decision in the plan record too.",
)


def list_case_table_passages(subject: str) -> tuple[str, ...]:
    return (
        f"A {subject} gets a case table in its Done when it stores something, waits for something,"
        " compares with the base branch, reads a file an agent wrote, or changes a message or who"
        f" may use a tool; a {subject} that does none of these gets none.",
        'Each row gives the expected result, or "can\'t happen, because" and the reason,',
        "and the coder writes a test for each expected result.",
        *(f"- **{name}**: {text}" for name, text in CASE_ROWS),
    )


def read_case_rows(role: str) -> list[tuple[str, str]]:
    lines = read_shipped_roles()[role].instructions.splitlines()
    start = next(index for index, line in enumerate(lines) if line.endswith("The rows are:")) + 1
    indent = " " * (len(lines[start]) - len(lines[start].lstrip()))
    rows = " ".join(
        " ".join(itertools.takewhile(lambda line: line.startswith(indent), lines[start:])).split()
    )
    return [(name, text) for name, text in re.findall(r"- \*\*(.+?)\*\*: (.*?)(?= - \*\*|$)", rows)]


def find_reviewer_done_part() -> str:
    text = reviewer_text()
    return text[text.index("**Done**: ") : text.index("**findings**: ")]


MERGE_PASS_GROUPS_SMALL_FINDINGS = (
    "Keep each task that changes behaviour as small as it logically can be: one change that makes"
    " sense on its own.",
    "A small finding is one that isn't blocking and whose fix changes no behaviour: tests, docs,"
    " or moving a rule to its right place.",
    "Put all of the review's small findings into one task, with a Where, Change and Done entry"
    " for each, and name every finding it covers in `findings`.",
    "A test or docs finding about a bug goes with that bug's task, not the small-fix task, and a"
    " blocking finding never goes into the small-fix task.",
)


def test_the_merge_pass_groups_the_reviews_small_findings_into_one_task() -> None:
    text = reviewer_text()
    check = text[text.index("## Check") : text.index("## File")]
    for passage in MERGE_PASS_GROUPS_SMALL_FINDINGS:
        assert passage in check, passage


def test_the_planner_gives_a_task_that_meets_the_rule_a_case_table_in_its_done_part() -> None:
    bullet = find_prompt_part(planner_text(), "Done")
    for passage in list_case_table_passages("task"):
        assert passage in bullet, passage


def test_the_merge_pass_gives_a_fix_that_meets_the_rule_a_case_table_in_its_done_part() -> None:
    done = find_reviewer_done_part()
    for passage in list_case_table_passages("fix"):
        assert passage in done, passage


def test_the_planner_and_the_merge_pass_list_the_same_case_table_rows_in_order() -> None:
    assert read_case_rows("planner") == list(CASE_ROWS)
    assert read_case_rows("reviewer") == read_case_rows("planner")


def test_only_the_planner_checks_the_case_table_against_the_concepts_and_the_decisions() -> None:
    bullet = find_prompt_part(planner_text(), "Done")
    reviewer = reviewer_text()
    for passage in PLANNER_CHECKS_THE_CASE_TABLE:
        assert passage in bullet, passage
        assert passage not in reviewer, passage


SUPER_LENS_LOOKS_THROUGH_ITS_LENS = (
    "A super review hands you a read-only snapshot of the codebase at its latest commit, which has"
    " passed the project's checks; orbit asks for one every few commits, or when the user does."
    " The task lists the commits landed since the last super review, the files they changed, and"
    " a sample of other code files orbit chose so that, review by review, every code file gets"
    " read.",
    "Start with the shape of the project: its configuration, its package layout and its own"
    " guidance (CLAUDE.md and the like), which says what structure the project means to keep."
    " Then read the files changed since the last super review and the sampled ones, and the"
    " concepts whose `covers` include them, and follow what you find into the code around them.",
    "The project's plans are recorded in numbered requirements docs in `docs/plans/`, each with a"
    " `status` of `in-progress` or `done`. Take one search over their titles and Goal lines to"
    " learn what each covers, and read a record in full only when a finding touches the code it"
    " covers, before you report anything about it.",
    "When code and a concept disagree, the concept is the suspect, unless the code contradicts a"
    " decision a plan records (`done` or `in-progress`), when the code is: that code is drift.",
    "Look only through your `review-*` lens skill. It owns one question and says what to look for"
    " and what it measures against. A problem another lens owns is that lens's to report: leave"
    " it. The checks pass and every commit has had its own review, so look for what only shows"
    " across commits and across the codebase.",
    "When the task is a review of fixes, check whether the findings your lens raised are fixed",
    "Give each one a verdict with `verify_finding`: its id, `resolved` or `unresolved`, and a"
    " note saying why.",
    "Judge the fix itself, not whether a proof passes: ask whether it removes the root cause the"
    " finding named rather than only the case it was shown with, whether it breaks the code near"
    " it, and whether it is what the finding asked for.",
    "Don't file tasks: you report findings, and the merge pass files them.",
    "favouring those that remove a whole class of problems, such as one shared implementation in"
    " place of several copies, over those that fix a single instance.",
    "Report each with `report_finding`:",
    "the path of a concept the code disagrees with",
)
SUPER_LENS_RETIRED_PHRASES = (
    "its README",
    "its docs bundle's `docs/index.md` and area indexes",
    "the user-facing docs say the behaviour changed on purpose",
    "**Latent bugs**",
    "**Structure that no longer fits**",
    "call suggest_task",
    "Your lenses are your `review-*` skills.",
)
LENS_QUESTIONS = {
    "review-style": "**Your question:** across the commits since the last super review and the"
    " sampled files, do names, docs, comments and function shape follow the conventions, beyond"
    " what the checks enforce?",
    "review-drift": "**Your question:** what has crept into the structure across the commits"
    " since the last super review and the sampled files?",
    "review-scaling": "**Your question:** across the commits since the last super review and the"
    " sampled files, what cost has built up?",
}
CODER_DEFERS_TEST_ISOLATION = (
    "Cover the error paths and edge cases the task names as well as the happy path, and keep tests"
    " independent of the machine and of each other, as `code-style` says."
)


def role_text(name: str) -> str:
    return " ".join(read_shipped_roles()[name].instructions.split())


@pytest.mark.parametrize("name", SUPER_LENS_REVIEWERS)
def test_each_super_lens_looks_through_its_one_lens_at_what_landed_and_reports(name: str) -> None:
    text = role_text(name)
    for passage in SUPER_LENS_LOOKS_THROUGH_ITS_LENS:
        assert passage in text, passage


@pytest.mark.parametrize("name", SUPER_LENS_REVIEWERS)
def test_a_super_lens_neither_files_tasks_nor_looks_through_every_lens(name: str) -> None:
    text = role_text(name)
    for phrase in SUPER_LENS_RETIRED_PHRASES:
        assert phrase not in text, phrase


def lens_text(name: str) -> str:
    return " ".join((SKILL_DIRECTORY / name / "SKILL.md").read_text(encoding="utf-8").split())


@pytest.mark.parametrize("name", LENS_QUESTIONS)
def test_the_super_review_lenses_ask_across_the_commits_since_and_the_sample(name: str) -> None:
    assert LENS_QUESTIONS[name] in lens_text(name)


def test_the_style_lens_reads_the_sampled_files_rather_than_leaving_older_code() -> None:
    assert "older code waits for its own tasks" not in lens_text("review-style")


def test_the_coder_keeps_tests_independent_as_code_style_says() -> None:
    text = role_text("coder")
    assert text.endswith(CODER_DEFERS_TEST_ISOLATION)
    assert "isolated from real files" not in text


CODER_STEPS_IN_ORDER = (
    "settle what reviewers most often find missing: - For each step that waits or changes several"
    " things, decide what happens on refusal, on failure partway, on cancel, on restart, and on a"
    " second call at once.",
    "Write the tests first",
    "Call `check_my_work`, and go through the lessons and the concepts it returns",
    "When you have `run_check`, run single checks with it while you work",
)


def test_the_coder_settles_questions_writes_tests_checks_itself_then_runs_the_checks() -> None:
    text = role_text("coder")
    positions = [text.find(step) for step in CODER_STEPS_IN_ORDER]
    assert -1 not in positions
    assert positions == sorted(positions)


def test_the_coder_counts_every_user_of_a_changed_rule_as_in_scope() -> None:
    assert (
        "count every user of a rule the task changes as part of it: each other reader, caller and"
        " concept of that rule changes with it." in role_text("coder")
    )


CODER_ADDS_A_CHECK = (
    "add a task check to `.orbit/config.toml`: a `[[verification.steps]]` entry with a `name` and"
    " a `command`, the program and its arguments as a list, and no `set`.",
    "A check your work adds or edits must pass on your work, beside every check configured now,"
    " before the work lands",
    "If the check needs a system tool the environment lacks, ask for it with needs_habitat first.",
)


def test_the_coder_adds_a_task_check_that_passes_before_landing_asking_for_its_tools_first() -> (
    None
):
    text = role_text("coder")
    section = text[text.index("## Adding a check") : text.index("## How to work")]
    for passage in CODER_ADDS_A_CHECK:
        assert passage in section, passage


CODER_SETTLES_BEFORE_THE_TESTS = (
    "Search for every other reader, caller and concept of each rule you change, and for a"
    " function that already holds each new rule.",
    "For each hold you add, such as a goal kept open or an id held to confirm, decide what"
    " lets go of it when the event it waits for never comes.",
    "Then turn each answer into a test.",
)


def test_the_coder_searches_for_users_releases_its_holds_and_turns_answers_into_tests() -> None:
    settle_step = find_step(role_text("coder"), "Before writing the tests, settle")
    for passage in CODER_SETTLES_BEFORE_THE_TESTS:
        assert passage in settle_step, passage


CODER_CHECKS_ITS_OWN_WORK = (
    "Reread the whole diff.",
    "Call `check_my_work`, and go through the lessons and the concepts it returns.",
    "Break each behaviour the task's Done names, in the code, watch a test fail, then put the"
    " code back.",
    "orbit reuses those passes only when no other tool call comes between them and"
    " `complete_task`.",
)


def test_the_coder_rereads_its_diff_and_breaks_each_done_behaviour_before_the_final_run() -> None:
    self_check_step = find_step(role_text("coder"), "Once the code works")
    for passage in CODER_CHECKS_ITS_OWN_WORK:
        assert passage in self_check_step, passage


def test_the_coder_reports_the_self_check_among_its_progress_stages() -> None:
    assert "implementation, self-check, checks, fixing" in role_text("coder")


CODER_KEEPS_THE_BUNDLE_TRUE = (
    "When the project has a docs bundle, keep it true",
    "Update the concepts your change makes untrue; when the area you change has no concept for"
    " it yet, create one and list it in the area's `index.md`. Concepts describe only what's"
    " built.",
    "`type: concept`, `title`, `description` (one line) and `covers`, globs of the code it"
    " describes, relative to the repository root.",
    "add a list item saying what changed to `docs/log.md`, under a `## YYYY-MM-DD` heading",
)


def test_the_coder_updates_the_concepts_its_change_affects_and_the_log() -> None:
    text = role_text("coder")
    for passage in CODER_KEEPS_THE_BUNDLE_TRUE:
        assert passage in text, passage


FIT_LENS_KEEPS_THE_BUNDLE_TRUE = (
    "You are the one lens that reads those concepts: read each, and check the change kept it true.",
    "Find them by searching the `title:` and `description:` lines of the docs bundle's front"
    " matter, as your instructions say, or by matching their `covers` globs against the changed"
    " files.",
    "A change that leaves the concepts it affects untrue, or a new behaviour in an area with no"
    " concept for it, without the concept written and listed in the area's `index.md`, or without"
    " its line in `docs/log.md`.",
    "the concepts whose `covers` include the changed code",
)
DOCS_BUNDLE_IN_THE_SAME_CHANGE = (
    "updates the project's docs bundle (its concepts) in the same change"
)
BUGS_LENS_CHECKS_THE_BUNDLE = (
    "the project's docs bundle (its concepts), including docs the change left stale"
)


def skill_file_text(skill: str, file: str) -> str:
    return " ".join((SKILL_DIRECTORY / skill / file).read_text(encoding="utf-8").split())


def test_the_fit_lens_checks_concepts_stay_true_listed_and_logged() -> None:
    text = lens_text("review-fit")
    for passage in FIT_LENS_KEEPS_THE_BUNDLE_TRUE:
        assert passage in text, passage


@pytest.mark.parametrize("file", ["SKILL.md", "writing.md"])
def test_code_style_has_a_visible_change_update_the_docs_bundle_in_the_same_change(
    file: str,
) -> None:
    assert DOCS_BUNDLE_IN_THE_SAME_CHANGE in skill_file_text("code-style", file)


GIVE_UP_ON_OUTSIDE_BLOCKERS = (
    "When something outside the files you may change blocks a repair or a proof, such as another"
    " test in the spec folder that fails to collect or a change the coder's work doesn't have"
    " yet, call `give_up` straight away, naming the file or change that blocks it. Nothing you do"
    " lets it land, so don't wait or sleep for it to change."
)


def test_the_prover_gives_up_at_once_on_a_blocker_outside_its_files() -> None:
    assert GIVE_UP_ON_OUTSIDE_BLOCKERS in role_text("prover")
    assert GIVE_UP_ON_OUTSIDE_BLOCKERS in skill_file_text("prove-finding", "SKILL.md")


def test_the_bugs_lens_measures_behaviour_against_the_docs_bundle() -> None:
    assert BUGS_LENS_CHECKS_THE_BUNDLE in lens_text("review-bugs")


FINDING_CONCEPTS = (
    "To find concepts, search the `title:` and `description:` lines of the docs bundle's front"
    " matter with your own search tool, case-insensitively, for a regex of 2–3 alternative words,"
    " such as `^(title|description):.*(fix|placement)` in `docs`, and read only the files that"
    " match. When nothing matches, browse `docs/index.md` and the area indexes."
)
RETIRED_INDEX_FIRST = "found from `docs/index.md` and its area indexes"


@pytest.mark.parametrize("name", sorted(INSTRUCTION_FILES))
def test_every_built_in_role_finds_concepts_by_grepping_front_matter(name: str) -> None:
    text = role_text(name)
    assert FINDING_CONCEPTS in text
    assert RETIRED_INDEX_FIRST not in text


README_RULES = (
    "README update",
    "updates the README",
    "README updated",
    "its README,",
)


def list_markdown_files(folder: Traversable) -> list[Traversable]:
    return [
        found
        for entry in folder.iterdir()
        for found in (
            list_markdown_files(entry)
            if entry.is_dir()
            else [entry]
            if entry.name.endswith(".md")
            else []
        )
    ]


def list_shipped_files() -> list[Traversable]:
    instructions = [path for path in FOLDER.iterdir() if path.name.endswith(".md")]
    return [
        *instructions,
        *list_markdown_files(SKILL_DIRECTORY),
        *list_markdown_files(PROJECT_SKILLS),
    ]


def shipped_texts() -> list[str]:
    return [" ".join(path.read_text(encoding="utf-8").split()) for path in list_shipped_files()]


def test_the_shipped_texts_include_skill_sub_files_and_project_skills() -> None:
    texts = shipped_texts()
    for path in (SKILL_DIRECTORY / "python" / "tests.md", PROJECT_SKILLS / "layers" / "SKILL.md"):
        assert " ".join(path.read_text(encoding="utf-8").split()) in texts, path


SHELL_SEARCHES = ("`rg ", "grep the", "grepping")


@pytest.mark.parametrize("phrase", SHELL_SEARCHES)
def test_no_role_or_skill_advises_searching_with_a_shell(phrase: str) -> None:
    advice = " ".join(read_run_command_advice().split())
    assert not any(phrase in text for text in shipped_texts() if text != advice)


def test_only_the_run_command_advice_mentions_run_command() -> None:
    shipped = [*list_markdown_files(FOLDER), *list_markdown_files(SKILL_DIRECTORY)]
    mentioning = [
        path.name for path in shipped if "run_command" in path.read_text(encoding="utf-8")
    ]
    assert mentioning == [RUN_COMMAND_FILE]


@pytest.mark.parametrize("phrase", README_RULES)
def test_no_shipped_instruction_or_skill_points_agents_at_the_readme_for_behaviour(
    phrase: str,
) -> None:
    assert not any(phrase in text for text in shipped_texts())


HABITAT_BUILDER_FETCHES = (
    "carries `https` to the hosts allowed, and answers everything else, plain `http` included,"
    " with 403",
    "`RUN echo https://packages.wolfi.dev/os > /etc/apk/repositories`",
    "start from an image that already has certificates",
    "s|http://deb.debian.org|https://deb.debian.org|g",
    "the ones downloads redirect to included",
    "run as user 1000, not root, each in a fresh container",
)


def test_the_habitat_builder_is_told_how_builds_reach_the_network() -> None:
    text = " ".join((FOLDER / "habitat-builder.md").read_text(encoding="utf-8").split())
    for passage in HABITAT_BUILDER_FETCHES:
        assert passage in text, passage


FORGE_SMITH_WORK = (
    "You have no shell: your container has no toolchain to run.",
    "test your recipe by proposing it: orbit builds each proposal, runs the project's setup and"
    " checks on it, and tells you what failed.",
    "Always install git in the image",
    "Orbit's code and tools still call it the habitat, as in `propose_habitat` and"
    " `.orbit/config.toml`'s `[habitat]`.",
)
SHELL_ADVICE = ("docker build", "podman build", "Bash", "run_command", "in your shell")


def test_the_habitat_builder_is_told_it_is_the_forge_smith() -> None:
    text = (FOLDER / "habitat-builder.md").read_text(encoding="utf-8")
    assert text.startswith("You are orbit's forge smith.")


def test_the_forge_smith_tests_its_recipe_by_proposing_it_and_installs_git() -> None:
    text = " ".join((FOLDER / "habitat-builder.md").read_text(encoding="utf-8").split())
    for passage in FORGE_SMITH_WORK:
        assert passage in text, passage


def test_the_forge_smith_is_never_told_to_run_a_command() -> None:
    text = (FOLDER / "habitat-builder.md").read_text(encoding="utf-8")
    assert not [advice for advice in SHELL_ADVICE if advice in text]


def test_the_package_hosts_the_habitat_builder_is_told_of_are_allowed_by_default() -> None:
    text = (FOLDER / "habitat-builder.md").read_text(encoding="utf-8")
    for host in ("deb.debian.org", "packages.wolfi.dev", "pypi.org", "registry.npmjs.org"):
        assert f"`{host}`" in text and host in PUBLIC_REGISTRIES


PLANNER_READS_ATTACHMENTS = (
    "Read each with your read tool and plan from an attached doc as from a long prompt, at every"
    " depth",
    "Uploads are never committed, so coders never see them: write every task to stand alone,"
    " carrying what it needs from an upload in its own words.",
    "- **Uploads**: the record cites each upload the plan came from by its path",
)


def test_the_planner_plans_from_attached_docs_and_keeps_tasks_standing_alone() -> None:
    text = planner_text()
    for passage in PLANNER_READS_ATTACHMENTS:
        assert passage in text, passage


SCENARIO_WRITER_RULES = (
    "Bind only to the interface the plan declares: its commands, events, CLI and signatures.",
    "When the plan requires a behaviour that no line covers, propose it with `propose_scenario`",
    "write one or more plain tests in the project's own test framework under `.orbit-hidden/`,"
    " each test's docstring being the scenario's sentence.",
    "Never write a scenario that needs a network: hidden runs have none.",
    "## Keeping scenarios hidden",
    "Other agents read reports, progress notes, task summaries and the repository. Keep every"
    " file, value and output of a scenario out of all of them",
    "Your progress notes and your summary name scenarios by title only.",
    "Task prompts aren't given to you, and you don't go looking for them in the task list",
)


def test_the_scenario_writer_keeps_scenarios_hidden_and_bound_to_the_declared_interface() -> None:
    text = " ".join((FOLDER / "scenario-writer.md").read_text(encoding="utf-8").split())
    for passage in SCENARIO_WRITER_RULES:
        assert passage in text, passage


@pytest.mark.parametrize("name", ["coder", OVERVIEW_WRITER])
def test_the_coder_and_overview_writer_end_with_one_no_step_run_check(name: str) -> None:
    text = " ".join(read_shipped_roles()[name].instructions.split())
    assert "Run every one of orbit's checks" not in text
    assert "When you have `run_check`" in text
    assert "As the last call before `complete_task`, run `run_check` with no step" in text


def find_step(text: str, opening: str) -> str:
    step = re.search(rf"\d\. {re.escape(opening)}.*?(?= \d\. |$)", text)
    assert step is not None, opening
    return step.group()


@pytest.mark.parametrize("name", ["coder", OVERVIEW_WRITER])
def test_the_coder_and_overview_writer_learn_a_named_check_may_run_only_what_changes_affect(
    name: str,
) -> None:
    text = " ".join(read_shipped_roles()[name].instructions.split())
    check_step = find_step(text, "When you have `run_check`")
    assert "may run only what your changes affect, and its output says so" in check_step
    assert "`run_check` with no step and verification run every check in full" in check_step
    assert "Unit tests" not in check_step


def test_the_coder_runs_a_no_step_run_check_before_claiming_done_again_after_a_fix() -> None:
    text = " ".join(read_shipped_roles()["coder"].instructions.split())
    fix_step = find_step(text, "When verification fails")
    assert "run that step again" in fix_step
    assert "`run_check` with no step as the last call before claiming done again" in fix_step


def test_the_planner_proposes_scenarios_but_never_reads_or_saves_them() -> None:
    tools = read_shipped_roles()["planner"].tools.orbit

    assert PROPOSE_SCENARIO in tools
    assert not {SAVE_SCENARIO, LIST_SCENARIOS, READ_SCENARIO} & set(tools)


def test_the_planners_record_declares_its_interface_and_lists_its_scenarios() -> None:
    text = planner_text()

    assert (
        "**Declared interface**, the commands, events, CLI and signatures scenarios may call, and"
        " how a test brings the system up and down (see `### Scenarios`); **Scenarios**, each"
        " scenario's title and its Given/When/Then sentence; **How it will be built**" in text
    )


PLANNER_BRING_UP_RULES = (
    "When a plan has scenarios, its declared interface also says how a test brings the system"
    " under test up to the state the scenarios start from, and down again: the entry point to"
    " call, every part it needs, the order they come in, any start step included, and what must"
    " be true first, such as a server started over a temporary database.",
    "It names the project's existing test helpers that build them, when there are any, and gives"
    " the signatures a scenario calls.",
    "A task that changes a declared interface, its bring-up included, updates the interface in"
    " the plan's record in the same task and adds a line starting `Interface changed:` to its"
    " `complete_task` summary, so say both in its prompt's Done.",
)


def test_the_planners_interface_says_how_a_test_brings_the_system_up_and_down() -> None:
    text = planner_text()
    for passage in PLANNER_BRING_UP_RULES:
        assert passage in text, passage


SCENARIO_WRITER_BRING_UP_RULES = (
    "the interface the plan declares (its commands, events, CLI and signatures, and how a test"
    " brings the system up and down)",
    "Bring the system up and down exactly as the plan's interface says: the entry point, the"
    " parts, their order and what must be true first, through the helpers and signatures it"
    " names. Check each against the code in your copy.",
    "When the interface leaves that out, or says what the code doesn't match, don't guess: write"
    " no scenario that depends on the guess, and say what's missing or wrong, naming the plan's"
    " record, in your `complete_task` summary, or in `give_up`'s reason when no scenario your"
    " task names can be written, without any scenario's code or values.",
    "A repair brings the system up the same way: when that part of the plan's interface is"
    " missing or doesn't match the code, say so in your summary rather than guessing.",
)


def test_the_scenario_writer_brings_the_system_up_as_the_interface_says_and_never_guesses() -> None:
    text = " ".join((FOLDER / "scenario-writer.md").read_text(encoding="utf-8").split())
    for passage in SCENARIO_WRITER_BRING_UP_RULES:
        assert passage in text, passage


@pytest.mark.parametrize("name", ["planner.md", "scenario-writer.md"])
@pytest.mark.parametrize("orbit_name", ["ControlPlane", "WorkspaceHost", "Control plane"])
def test_the_bring_up_rule_names_nothing_of_orbit_itself(name: str, orbit_name: str) -> None:
    text = (FOLDER / name).read_text(encoding="utf-8")
    assert orbit_name not in text


def test_orbits_own_skill_gives_orbits_bring_up_as_the_example() -> None:
    text = " ".join(ORBIT_SKILL.read_text(encoding="utf-8").split())
    assert "## Scenarios" in text
    for name in ("`ControlPlane`", "`served(", "`session_for(", "`prove_habitat(", "start()"):
        assert name in text, name


BRING_UP_HELPERS = (
    agent_fakes.session_for,
    agent_fakes.served,
    agent_fakes.greet,
    agent_fakes.send,
    agent_fakes.payloads,
    habitat_path.prove_habitat,
)


def find_call_form(text: str, name: str) -> re.Match[str]:
    call_form = re.search(
        rf"`{name}\((?P<parameters>[^`]*?)\)(?: -> (?P<returns>[^`]+))?`.*?"
        r"\(`(?P<path>tests/[\w/]+\.py)`\)",
        text,
    )
    assert call_form is not None, name
    return call_form


def name_parameter(parameter: inspect.Parameter) -> str:
    match parameter.kind:
        case inspect.Parameter.VAR_POSITIONAL:
            return f"*{parameter.name}"
        case inspect.Parameter.VAR_KEYWORD:
            return f"**{parameter.name}"
        case _:
            return parameter.name


def name_annotation(annotation: Any) -> str:
    arguments = typing.get_args(annotation)
    origin = typing.get_origin(annotation)
    return (
        f"{origin.__name__}[{', '.join(name_annotation(argument) for argument in arguments)}]"
        if origin is not None
        else annotation.__name__
    )


@pytest.mark.parametrize("helper", BRING_UP_HELPERS, ids=lambda helper: helper.__name__)
def test_orbits_own_skill_names_each_bring_up_helper_as_its_code_defines_it(
    helper: Callable[..., Any],
) -> None:
    text = " ".join(ORBIT_SKILL.read_text(encoding="utf-8").split())
    call_form = find_call_form(text, helper.__name__)
    signature = inspect.signature(helper)
    named = [part.split("=")[0].strip() for part in call_form["parameters"].split(",")]
    returns = call_form["returns"]

    assert Path(inspect.getfile(helper)) == ORBIT_SKILL.parents[3] / call_form["path"]
    assert named == [name_parameter(parameter) for parameter in signature.parameters.values()]
    assert returns is None or returns == name_annotation(signature.return_annotation)


def test_the_planner_proposes_a_line_per_behaviour_and_cites_it_in_the_done_part() -> None:
    text = planner_text()

    assert "Cite, word for word, the sentence of each scenario the task helps deliver." in text
    assert (
        "After proposing a phase's tasks, call `propose_scenario` once per behaviour line" in text
    )
    assert "`needs`, the draft ids of the tasks that deliver it" in text
    assert "A goal with no component boundary declares none and proposes no scenarios." in text
    assert "never consult or message it." in text
    assert (
        "a scenario's step code, fixtures and example values never go in a prompt or the record"
        in text
    )


WHY_A_SCENARIO_MATTERS = (
    "`without`, one line on what goes wrong if the behaviour doesn't hold",
    "the owner's design, doesn't state",
    'without "someone types 10,000 hours and one test runs for over a year", adds "a limit of'
    ' one week".',
    "Like the sentence, neither gives a value or a step from the test.",
)


@pytest.mark.parametrize("role", ["planner.md", "scenario-writer.md"])
def test_the_proposers_say_why_a_scenario_matters_and_what_it_adds(role: str) -> None:
    text = " ".join((FOLDER / role).read_text(encoding="utf-8").split())
    for passage in WHY_A_SCENARIO_MATTERS:
        assert passage in text, passage
    assert "`adds`" in text
