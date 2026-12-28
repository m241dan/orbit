from importlib.resources import files
from pathlib import Path

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.proving import build_finding_values
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    Finding,
    LandedSince,
    MergeBriefing,
    OwnReview,
    ReviewJob,
    SuperReview,
    commit_review,
    finished_values,
    quote_diff,
    review_values,
    tell_landed_since,
    word_last_run,
)
from orbit.agent.domain.triggers import (
    EVENTS,
    FINDINGS_REPORTED,
    REVIEWS_FINISHED,
    SCENARIO_SAVED,
    TASK_LANDED,
    GuardName,
    Trigger,
    TriggerEvent,
    classify_whole_review,
    find_template_variables,
    listening,
    render_template,
)
from orbit.agent.external.built_in_triggers import (
    TRIGGER_DIRECTORY,
    read_built_in_triggers,
    read_template_files,
)
from orbit.protocol import BUILT_IN_ROLE_NAMES, CODER

FOLDER = files("orbit.agent.external") / "triggers"
READS = ["docs/triggers/built-in.md"]
BUILT_IN_DOC = Path(__file__).parent.parent / "docs" / "triggers" / "built-in.md"
SHIPPED = read_built_in_triggers()
TEMPLATES = read_template_files()


def template(name: str) -> str:
    prompt = SHIPPED[name].prompt
    assert prompt is not None
    return prompt


def directory(tmp_path: Path, triggers: str, **templates: str) -> Path:
    (tmp_path / "triggers.toml").write_text(triggers, encoding="utf-8")
    for name, text in templates.items():
        (tmp_path / f"{name}.md").write_text(text, encoding="utf-8")
    return tmp_path


LENSES = ("fit", "bugs", "tests", "logic", "security", "performance")

EVERY_BATCH = ("bugs", "tests")

NARROW: tuple[GuardName, ...] = ("review-rounds", "raised-finding")

CODE_LENSES = ("bugs", "tests", "logic", "security", "performance")

SUPER_LENSES = ("style-reviewer", "drift-reviewer", "scaling-reviewer")


def lens_guards(lens: str) -> tuple[GuardName, ...]:
    rounds: tuple[GuardName, ...] = ("review-rounds",) if lens in EVERY_BATCH else NARROW
    return (*rounds, "code-changed") if lens in CODE_LENSES else rounds


def test_the_shipped_triggers_are_the_records_in_order() -> None:
    fields = {
        name: trigger.model_copy(update={"prompt": None}) for name, trigger in SHIPPED.items()
    }
    assert fields == {
        **{
            f"{lens}-review": Trigger(
                on="task_landed",
                role=f"{lens}-reviewer",
                guards=lens_guards(lens),
                tab="review",
            )
            for lens in LENSES
        },
        "prove": Trigger(
            on="findings_reported",
            role="prover",
            when={"review": ("commit", "batch")},
            guards=("checks-configured",),
            tab="review",
        ),
        "merge-pass": Trigger(
            on="reviews_finished",
            role="reviewer",
            when={"findings": "some", "review": ("commit", "batch", "set")},
            tab="review",
            place="next",
        ),
        "super-merge-pass": Trigger(
            on="reviews_finished",
            role="reviewer",
            when={"findings": "some", "review": "super"},
            tab="super-review",
            place="end",
        ),
        "super-review": Trigger(
            on="commits",
            role=SUPER_LENSES,
            when={"origin": ("manual", "planner")},
            guards=("suggestions-pending",),
            every=10,
            manual=True,
            label="Super review",
            tab="super-review",
        ),
        "knowledge-review": Trigger(
            on="commits",
            role="knowledge-reviewer",
            when={"origin": ("manual", "planner")},
            guards=("suggestions-pending", "bundle-present"),
            every=10,
            manual=True,
            label="Knowledge review",
            tab="knowledge-review",
        ),
        "knowledge-sweep": Trigger(
            on="commits",
            role="knowledge-reviewer",
            when={"origin": ("manual", "planner")},
            guards=("suggestions-pending", "bundle-present"),
            every=50,
            manual=True,
            label="Knowledge sweep",
            tab="knowledge-review",
        ),
        "lessons": Trigger(
            on="commits",
            role="lessons-writer",
            when={"origin": ("manual", "planner")},
            guards=("suggestions-pending",),
            every=10,
            manual=True,
            label="Lessons",
            tab="lessons",
        ),
        "super-fix-review": Trigger(
            on="task_landed",
            role=SUPER_LENSES,
            when={"review": "batch"},
            guards=NARROW,
            tab="review",
        ),
        "overview": Trigger(
            on="manual",
            role="overview-writer",
            guards=("not-queued",),
            manual=True,
            label="Update overview",
            tab="overview",
        ),
        "scenarios": Trigger(
            on="task_landed",
            checks="scenarios",
            when={"review": "commit"},
            guards=("scenario-ready",),
        ),
        "scenario-saved": Trigger(
            on="scenario_saved", checks="scenarios", guards=("scenario-ready",)
        ),
    }


def test_each_prompt_is_the_text_of_the_template_beside_triggers_toml_it_names() -> None:
    assert {
        **{f"{lens}-review": "lens-review.md" for lens in LENSES},
        "prove": "prove-finding.md",
        "merge-pass": "merge-pass.md",
        "super-merge-pass": "merge-pass.md",
        "super-review": "super-review.md",
        "knowledge-review": "knowledge-review.md",
        "knowledge-sweep": "knowledge-sweep.md",
        "lessons": "lessons.md",
        "super-fix-review": "lens-review.md",
        "overview": "overview.md",
    } == TEMPLATES
    for name, file in TEMPLATES.items():
        assert template(name) == (FOLDER / file).read_text(encoding="utf-8").strip()


def test_every_template_beside_triggers_toml_is_one_a_trigger_names() -> None:
    names = {entry.name for entry in FOLDER.iterdir() if entry.name.endswith(".md")}
    assert names == set(TEMPLATES.values())


@pytest.mark.parametrize(
    ("review", "tab"),
    [("commit", "review"), ("batch", "review"), ("set", "review"), ("super", "super-review")],
)
def test_a_finished_review_with_findings_queues_one_merge_pass_in_its_kinds_tab(
    review: str, tab: str
) -> None:
    event = TriggerEvent(REVIEWS_FINISHED, {"findings": "some", "review": review})
    fired = listening(SHIPPED, event, BUILT_IN_ROLE_NAMES, None)
    assert [(trigger.roles, trigger.tab) for _, trigger in fired] == [(("reviewer",), tab)]


@pytest.mark.parametrize("review", ["commit", "batch", "set", "super"])
def test_a_finished_review_without_findings_queues_nothing(review: str) -> None:
    event = TriggerEvent(REVIEWS_FINISHED, {"findings": "none", "review": review})
    assert listening(SHIPPED, event, BUILT_IN_ROLE_NAMES, None) == []


@pytest.mark.parametrize(("review", "fired"), [("commit", ["scenarios"]), ("batch", [])])
def test_a_landings_own_review_runs_the_scenarios_and_a_batchs_review_doesnt_again(
    review: str, fired: list[str]
) -> None:
    event = TriggerEvent(TASK_LANDED, {"role": CODER, "origin": "manual", "review": review})
    found = listening(SHIPPED, event, BUILT_IN_ROLE_NAMES, commit_review("1", "c1"))
    assert [name for name, trigger in found if trigger.checks is not None] == fired


def test_a_saved_scenario_runs_the_scenarios() -> None:
    found = listening(SHIPPED, TriggerEvent(SCENARIO_SAVED, {}), BUILT_IN_ROLE_NAMES, None)
    assert [(name, trigger.checks) for name, trigger in found] == [("scenario-saved", "scenarios")]


def test_the_overview_template_names_the_page_and_its_assets_and_takes_no_variables() -> None:
    assert template("overview") == (
        "Update the project overview at docs/overview.html, with artifact sources in"
        " docs/overview-assets/, as the overview skill says."
    )
    assert render_template(template("overview"), {}) == template("overview")


def test_the_built_in_triggers_concept_lists_every_shipped_trigger() -> None:
    doc = BUILT_IN_DOC.read_text(encoding="utf-8")
    assert all(f"| `{name}` |" in doc for name in SHIPPED)


def test_the_package_directory_is_the_one_read_by_default() -> None:
    assert read_built_in_triggers(TRIGGER_DIRECTORY) == SHIPPED


def test_an_inline_prompt_is_the_text_itself(tmp_path: Path) -> None:
    folder = directory(tmp_path, '[triggers.x]\non = "manual"\nrole = "coder"\nprompt = "Go"\n')
    assert read_built_in_triggers(folder)["x"].prompt == "Go"
    assert read_template_files(folder) == {}


def test_a_trigger_running_a_set_is_refused_with_no_template_as_the_package_has_no_sets(
    tmp_path: Path,
) -> None:
    folder = directory(tmp_path, '[triggers.x]\non = "session_started"\nchecks = "slow"\n')
    with pytest.raises(ConfigError) as raised:
        read_built_in_triggers(folder)
    assert str(raised.value) == (
        f"{tmp_path / 'triggers.toml'}: triggers.x.checks: slow isn't a set a step is in; no step"
        " is in a set."
    )
    assert read_template_files(folder) == {}


def test_a_missing_template_is_refused_naming_it(tmp_path: Path) -> None:
    folder = directory(tmp_path, '[triggers.x]\non = "manual"\nrole = "coder"\nprompt = "x.md"\n')
    with pytest.raises(ConfigError, match=f"^{tmp_path / 'x.md'}: "):
        read_built_in_triggers(folder)


def test_an_invalid_trigger_is_refused_naming_the_file(tmp_path: Path) -> None:
    folder = directory(tmp_path, '[triggers.x]\non = "someday"\n')
    with pytest.raises(ConfigError, match=f"^{tmp_path / 'triggers.toml'}: triggers.x.on: "):
        read_built_in_triggers(folder)
    with pytest.raises(ConfigError, match=f"^{tmp_path / 'triggers.toml'}: triggers.x.on: "):
        read_template_files(folder)


def test_a_template_using_a_variable_its_event_lacks_is_refused_naming_the_file(
    tmp_path: Path,
) -> None:
    triggers = '[triggers.x]\non = "task_finished"\nrole = "coder"\nprompt = "x.md"\n'
    folder = directory(tmp_path, triggers, x="Look at {diff}")
    with pytest.raises(ConfigError) as raised:
        read_built_in_triggers(folder)
    assert str(raised.value) == (
        f"{tmp_path / 'triggers.toml'}: triggers.x.prompt: {{diff}} isn't a variable of"
        " task_finished; its variables are {trigger}."
    )


def test_a_trigger_for_a_role_orbit_doesnt_ship_is_refused(tmp_path: Path) -> None:
    folder = directory(tmp_path, '[triggers.x]\non = "manual"\nrole = "tidier"\nprompt = "Go"\n')
    with pytest.raises(ConfigError, match=r"triggers\.x\.role: tidier isn't a role; the roles are"):
        read_built_in_triggers(folder)


COMMIT = "0123456789abcdef"
DIFF = "Add the thing\n\ndiff --git a/x.py b/x.py\n+x = 1\n\n\n+y = 2\n"
PENDING = ("Tidy the parser", "Speed up the tests")
LANDED = LandedSince(subjects=("Fix the lexer", "Name the tokens"))
LANDED_HEADING = "Landed since (check your findings against these):"
QUEUED = "Tasks already queued (don't suggest these):\n- Tidy the parser\n- Speed up the tests"
REVIEWS = {
    "a commit": (
        ReviewJob(commits=(COMMIT,), round=0, kind=CommitReview()),
        (),
        LandedSince(),
        ("Review commit 0123456",),
    ),
    "a commit with queued tasks and landings since": (
        ReviewJob(commits=(COMMIT,), round=0, kind=CommitReview()),
        PENDING,
        LANDED,
        (
            "Review commit 0123456",
            QUEUED,
            f"{LANDED_HEADING}\n- Fix the lexer\n- Name the tokens",
        ),
    ),
    "a batch with missing tasks": (
        ReviewJob(
            commits=("aaaaaaaaa", COMMIT), round=1, kind=BatchReview("batch-2", missing=("4", "7"))
        ),
        PENDING,
        LandedSince(),
        (
            "Review the 2 commits made for review batch-2",
            "Task 4 of that review ended without landing a commit.",
            "Task 7 of that review ended without landing a commit.",
            QUEUED,
        ),
    ),
    "a batch with a missing task and landings since": (
        ReviewJob(commits=(COMMIT,), round=2, kind=BatchReview("batch-3", missing=("9",))),
        (),
        LANDED,
        (
            "Review the 1 commits made for review batch-3",
            "Task 9 of that review ended without landing a commit.",
            f"{LANDED_HEADING}\n- Fix the lexer\n- Name the tokens",
        ),
    ),
}


@pytest.mark.parametrize("lens", LENSES)
@pytest.mark.parametrize("case", list(REVIEWS))
def test_each_lens_template_renders_a_review_of_commits_without_a_cap(lens: str, case: str) -> None:
    job, pending, landed, paragraphs = REVIEWS[case]
    values = quote_diff(review_values(job, 5, pending, landed), DIFF) | {
        "trigger": f"{lens}-review",
        "task": "3",
        "task_skills": "python",
    }
    rendered = render_template(template(f"{lens}-review"), values)
    assert rendered == "\n\n".join([*paragraphs, DIFF])


@pytest.mark.parametrize("case", list(REVIEWS))
@pytest.mark.parametrize("diff", [DIFF, f"\n+new\n\n{LANDED_HEADING}\n- x\n\n+more"])
@pytest.mark.parametrize("listed", [(), ("Fix the lexer",)])
def test_the_review_template_told_what_landed_as_it_starts_lists_only_that(
    case: str, diff: str, listed: tuple[str, ...]
) -> None:
    job, pending, landed, paragraphs = REVIEWS[case]
    queued = review_values(job, 5, pending, LandedSince(listed)) | {"trigger": "fit-review"}
    values = quote_diff(tell_landed_since(queued, landed.subjects), diff)
    rendered = render_template(template("fit-review"), values)
    assert rendered == "\n\n".join([*paragraphs, diff])


FINDINGS = (
    Finding("F1", "bugs-reviewer", "Off by one", "In parse(), the last line is lost.", "blocking"),
    Finding("F2", "tests-reviewer", "No test of the last line", "", "normal"),
)


def test_the_merge_pass_template_renders_the_cap_lists_messages_and_findings() -> None:
    job = ReviewJob(commits=(COMMIT,), round=0, kind=CommitReview())
    briefing = MergeBriefing(PENDING, LANDED.subjects, ("Add it\n\nPlan: docs/x.md",))
    values = finished_values(job, FINDINGS, 5, briefing) | {"trigger": "merge-pass"}
    assert render_template(template("merge-pass"), values) == "\n\n".join(
        [
            "Merge the findings of the review of commit 0123456",
            "You may file at most 5 tasks.",
            "Tasks already queued (don't suggest these):\n- Tidy the parser\n- Speed up the tests",
            f"{LANDED_HEADING}\n- Fix the lexer\n- Name the tokens",
            "Reviewed commit 0123456:\n    Add it\n\n    Plan: docs/x.md",
            "F1 · bugs-reviewer · blocking: Off by one\nIn parse(), the last line is lost.",
            "F2 · tests-reviewer · normal: No test of the last line",
        ]
    )


def test_the_prove_template_uses_only_the_variables_findings_reported_gives() -> None:
    assert SHIPPED["prove"].on == FINDINGS_REPORTED
    assert set(find_template_variables(template("prove"))) <= set(
        EVENTS[FINDINGS_REPORTED].variables
    )


def test_the_prove_template_names_the_finding_the_spec_folders_attach_proof_and_cannot_prove() -> (
    None
):
    finding = Finding(
        id="F2",
        role="bugs-reviewer",
        title="Crash on empty input",
        body="parse('') raises.",
        severity="blocking",
        kind="unhandled_failure",
    )
    values = build_finding_values(finding, COMMIT, "spec") | {"trigger": "prove"}
    assert render_template(template("prove"), values) == "\n\n".join(
        [
            "Prove finding F2 of the review of commit 0123456",
            "The bugs-reviewer reported this blocking finding about commit 0123456, which your"
            " copy of the\nrepository is at:",
            "F2 · bugs-reviewer · blocking · unhandled_failure: Crash on empty input",
            "parse('') raises.",
            "Reproduce it at that commit. A rule goes first: if a linter the project already has"
            " can catch\nthe bug, put the rule's files in spec/lint/, with one example it must"
            " flag, named flag.<ext>,\nand one it must accept, named accept.<ext>. Otherwise,"
            " write a test that fails on an assertion,\nin spec/bug-regression/.",
            "When your proof is ready, call attach_proof with F2, its kind, its files, its command"
            " and,\nfor a rule, the place it must flag. Orbit runs it at 0123456 in a fresh"
            " checkout holding only its\nfiles, and replies; your task is done once it confirms"
            " the proof. If Orbit says nothing runs your\nproof's subfolder yet, attach it again"
            " with folder_command, the command that runs every proof\nin that subfolder, which"
            " must fail as your proof does.",
            "If you can't reproduce it, call cannot_prove with F2 and the reason.",
        ]
    )


def test_the_merge_pass_template_leaves_out_empty_lists() -> None:
    job = ReviewJob(commits=(COMMIT,), round=1, kind=BatchReview("batch-2"))
    values = finished_values(job, FINDINGS[1:], 3, MergeBriefing()) | {"trigger": "merge-pass"}
    assert render_template(template("merge-pass"), values) == "\n\n".join(
        [
            "Merge the findings of the review of the 1 commits made for review batch-2",
            "You may file at most 3 tasks.",
            "F2 · tests-reviewer · normal: No test of the last line",
        ]
    )


SUPER = ReviewJob(commits=(COMMIT,), round=0, kind=SuperReview())
SUPER_REVIEWS = {
    "the first": ((), LandedSince(), ("Super review of the codebase at 0123456",)),
    "commits, changed files and a sample": (
        PENDING,
        LandedSince(
            subjects=("Fix the lexer", "Name the tokens"),
            files=("src/b.py", "src/a.py"),
            sampled=("src/c.py", "src/d.py"),
        ),
        (
            "Super review of the codebase at 0123456",
            QUEUED,
            "Commits since the last super review:\n- Fix the lexer\n- Name the tokens",
            "Files they changed:\n- src/a.py\n- src/b.py",
            "Sampled files (read these too):\n- src/c.py\n- src/d.py",
        ),
    ),
    "commits that changed no files, without a sample": (
        (),
        LandedSince(subjects=("Empty",)),
        (
            "Super review of the codebase at 0123456",
            "Commits since the last super review:\n- Empty",
        ),
    ),
    "only a sample": (
        PENDING,
        LandedSince(sampled=("src/c.py",)),
        (
            "Super review of the codebase at 0123456",
            QUEUED,
            "Sampled files (read these too):\n- src/c.py",
        ),
    ),
}


@pytest.mark.parametrize("case", list(SUPER_REVIEWS))
def test_the_super_review_template_renders_a_super_review_without_a_cap(case: str) -> None:
    pending, landed, paragraphs = SUPER_REVIEWS[case]
    values = review_values(SUPER, 10, pending, landed) | {"trigger": "super-review"}
    assert render_template(template("super-review"), values) == "\n\n".join(paragraphs)


LESSONS = ReviewJob(commits=(COMMIT,), round=0, kind=OwnReview("lessons"))
LESSONS_OPENING = (
    "Draft changes to this project's lessons at commit 0123456, as your instructions say: read the"
    " findings with list_findings as below, read the current lessons, and suggest only what the"
    " findings show repeating."
)
FIRST_RUN = (
    "This is your first run; call list_findings without since, and read only the window your"
    " instructions give."
)


def test_the_shipped_lessons_trigger_is_a_review_of_its_own() -> None:
    variables = find_template_variables(template("lessons"))
    assert classify_whole_review("lessons", variables) == OwnReview("lessons")


def test_the_lessons_template_on_a_first_run_names_no_last_commit_and_lists_nothing() -> None:
    values = review_values(LESSONS, 10, (), LandedSince()) | {"trigger": "lessons"}
    assert render_template(template("lessons"), values) == "\n\n".join([LESSONS_OPENING, FIRST_RUN])


def test_the_lessons_template_on_a_first_run_never_reads_of_a_last_run() -> None:
    values = review_values(LESSONS, 10, (), LandedSince()) | {"trigger": "lessons"}
    assert "last run" not in render_template(template("lessons"), values)


def test_the_lessons_template_with_a_last_commit_words_its_last_run_once() -> None:
    landed = LandedSince(subjects=("Fix the lexer",), since="fedcba9876")
    values = review_values(LESSONS, 10, (), landed) | {"trigger": "lessons"}
    assert render_template(template("lessons"), values).count(word_last_run("fedcba9876")) == 1


def test_the_lessons_template_names_its_last_commit_and_the_commits_since_in_full() -> None:
    landed = LandedSince(subjects=("Fix the lexer",), files=("src/a.py",), since="fedcba9876")
    values = review_values(LESSONS, 10, PENDING, landed) | {"trigger": "lessons"}
    assert render_template(template("lessons"), values) == "\n\n".join(
        [
            LESSONS_OPENING,
            "Your last run was at commit fedcba9876; call list_findings with since set to"
            " fedcba9876.",
            "Commits since the last lessons run:\n- Fix the lexer",
            QUEUED,
        ]
    )
