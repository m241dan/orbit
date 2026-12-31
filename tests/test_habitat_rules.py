from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.checks import CONFIG_PATH, Setup
from orbit.agent.domain.containers import BindMount, ContainerSpec, RunNetwork, TestAccess
from orbit.agent.domain.habitat_inputs import (
    InputBaseline,
    can_change_habitat_inputs,
    choose_input_baseline,
    find_habitat_inputs,
    find_stale_inputs,
)
from orbit.agent.domain.habitat_proofs import (
    NoProofSteps,
    ProofMounts,
    ProofStart,
    ProofSteps,
    StepRun,
    build_proof_spec,
    choose_checkout_modes,
    choose_proof_steps,
    choose_test_access,
    choose_tmp_size,
    end_proof,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import (
    HABITAT_CONFIG_REFUSAL,
    HABITAT_DOCKERFILE_REFUSAL,
    MAX_LAST_FAILURE_CHARACTERS,
    BuildActivity,
    BuildBlocked,
    DetectionView,
    HabitatOrigin,
    HabitatRecord,
    LandingChange,
    ProvenBuild,
    break_habitat,
    can_start_rebuild,
    check_build,
    detect_habitat,
    find_dockerfile,
    is_built_on_open,
    list_dockerfile_candidates,
    mark_stale,
    prove,
    read_configured_dockerfile,
    refuse_habitat_change,
    start_building,
    start_habitat,
    start_proving,
    word_failure,
    word_phase_failure,
    word_rebuild_reason,
    word_record_save_failure,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatPhase, HabitatState
from orbit.protocol.habitats import (
    HABITAT_BUILD_RUNNING,
    NO_HABITAT_DOCKERFILE,
    HabitatRefusal,
)

ORIGIN = HabitatOrigin("repository", "Containerfile", None)
INPUTS = {"uv.lock": "blob-uv", ".nvmrc": "blob-nvm", "Containerfile": "blob-cf"}
PROVEN = replace(
    start_habitat("w1", ORIGIN, ()),
    habitat_digest="sha256:habitat",
    slice_digest="sha256:slice",
    inputs=INPUTS,
    state="proven",
    built_at_commit="abc123",
    proven_at=datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
)
LINT = VerificationStep("lint", ("ruff", "check"))
TESTS = VerificationStep("tests", ("pytest",))


def test_the_inputs_are_the_dockerfile_configured_paths_and_lockfiles() -> None:
    files = {
        "uv.lock",
        "web/package-lock.json",
        "deploy/Containerfile",
        "src/a.py",
        ".python-version",
        "tools/setup-worktree.sh",
        "requirements-dev.txt",
    }
    config = HabitatConfig(dockerfile="deploy/Containerfile", inputs=("tools/setup-worktree.sh",))
    setup = Setup(command=("uv", "sync"), watch=("uv.lock",))

    assert find_habitat_inputs(files, "deploy/Containerfile", config, setup) == files - {"src/a.py"}


def test_dockerignores_at_the_root_and_beside_the_dockerfile_are_inputs() -> None:
    files = {".dockerignore", "deploy/.dockerignore", "deploy/Dockerfile", "other/.dockerignore"}

    assert find_habitat_inputs(files, "deploy/Dockerfile", None, None) == {
        ".dockerignore",
        "deploy/.dockerignore",
        "deploy/Dockerfile",
    }


def test_configured_paths_that_arent_tracked_are_not_inputs() -> None:
    config = HabitatConfig(inputs=("tools/missing.sh",))
    setup = Setup(command=("make",), watch=("missing.lock",))

    assert find_habitat_inputs({"src/a.py"}, "Containerfile", config, setup) == frozenset()


@pytest.mark.parametrize("spelling", ["./tools/x.sh", "tools//x.sh", "tools/./x.sh"])
def test_configured_inputs_match_their_git_path_however_spelled(spelling: str) -> None:
    config = HabitatConfig(inputs=(spelling,))

    assert find_habitat_inputs({"tools/x.sh"}, None, config, None) == {"tools/x.sh"}


TOUCHING_CONFIG = HabitatConfig(inputs=("./tools/x.sh",))
TOUCHING_SETUP = Setup(command=("sh", "setup.sh"), watch=("setup.sh",))


@pytest.mark.parametrize(
    ("changed", "touches"),
    [
        ((), False),
        (("src/a.py", "README.md"), False),
        (("src/a.py", "uv.lock"), True),
        (("web/package-lock.json",), True),
        (("requirements-dev.txt",), True),
        (("requirements.in",), False),
        (("deploy/Containerfile",), True),
        (("other/Containerfile",), True),
        (("deploy/.dockerignore",), True),
        ((".dockerignore",), True),
        (("other/.dockerignore",), False),
        (("tools/x.sh",), True),
        (("tools/y.sh",), False),
        (("setup.sh",), True),
        (("deploy/custom.Dockerfile",), False),
    ],
)
def test_a_landing_touches_the_habitat_inputs_only_through_a_path_that_could_be_one(
    changed: tuple[str, ...], touches: bool
) -> None:
    assert (
        can_change_habitat_inputs(changed, "deploy/Containerfile", TOUCHING_CONFIG, TOUCHING_SETUP)
        == touches
    )


@pytest.mark.parametrize(
    ("changed", "dockerfile_path", "touches"),
    [
        (("build/habitat",), "build/habitat", True),
        (("build/.dockerignore",), "build/habitat", True),
        (("build/habitat",), None, False),
        (("tools/x.sh", "setup.sh"), None, False),
    ],
)
def test_the_dockerfile_and_whats_configured_touch_the_inputs_only_when_they_are_so(
    changed: tuple[str, ...], dockerfile_path: str | None, touches: bool
) -> None:
    assert can_change_habitat_inputs(changed, dockerfile_path, None, None) == touches


@pytest.mark.parametrize(
    ("configured", "candidates"),
    [
        ((), {"Containerfile", "Dockerfile"}),
        ((None, None), {"Containerfile", "Dockerfile"}),
        (("./deploy//Dockerfile",), {"Containerfile", "Dockerfile", "deploy/Dockerfile"}),
        (
            ("a/Dockerfile", None, "b/Dockerfile"),
            {"Containerfile", "Dockerfile", "a/Dockerfile", "b/Dockerfile"},
        ),
    ],
)
def test_the_dockerfile_candidates_are_the_root_ones_and_each_configured_normalized(
    configured: tuple[str | None, ...], candidates: set[str]
) -> None:
    assert list_dockerfile_candidates(configured) == candidates


@pytest.mark.parametrize("configured", [None, "deploy/Dockerfile", "./Dockerfile", "missing"])
@pytest.mark.parametrize(
    "files",
    [
        set(),
        {"Containerfile", "Dockerfile", "src/a.py"},
        {"Dockerfile", "deploy/Dockerfile"},
        {"deploy/Dockerfile", "src/a.py"},
    ],
)
def test_the_dockerfile_found_among_the_candidates_tracked_is_that_found_among_all(
    configured: str | None, files: set[str]
) -> None:
    tracked = files & list_dockerfile_candidates((configured,))
    assert find_dockerfile(tracked, configured) == find_dockerfile(files, configured)


@pytest.mark.parametrize("spelling", ["./deploy//Dockerfile", "deploy//Dockerfile"])
def test_a_configured_dockerfile_is_found_by_its_git_path_however_spelled(spelling: str) -> None:
    assert find_dockerfile({"deploy/Dockerfile"}, spelling) == "deploy/Dockerfile"


def test_a_configured_dockerfile_that_isnt_tracked_however_spelled_is_not_found() -> None:
    assert find_dockerfile({"Dockerfile"}, "./deploy/Dockerfile") is None


def test_detection_records_a_configured_dockerfile_by_its_git_path() -> None:
    config = HabitatConfig(dockerfile="./deploy/Dockerfile")

    record = detect_habitat("w1", config, {"deploy/Dockerfile"}, None)

    assert (record.dockerfile_path, record.last_failure) == ("deploy/Dockerfile", None)


def test_detection_keeps_a_stored_record_of_the_same_dockerfile_however_spelled() -> None:
    stored = replace(
        detect_habitat(
            "w1", HabitatConfig(dockerfile="deploy/Dockerfile"), {"deploy/Dockerfile"}, None
        ),
        state="proven",
    )
    config = HabitatConfig(dockerfile="./deploy//Dockerfile")

    assert detect_habitat("w1", config, {"deploy/Dockerfile"}, stored) is stored


def test_detection_adds_the_configs_new_hosts_to_a_stored_record_and_keeps_the_rest() -> None:
    files = {"Dockerfile"}
    first = detect_habitat("w1", HabitatConfig(allowed_hosts=("a.example",)), files, None)
    stored = replace(first, state="proven", allowed_hosts=("a.example", "confirmed.example"))
    config = HabitatConfig(allowed_hosts=("a.example", "b.example"))

    assert detect_habitat("w1", config, files, stored) == replace(
        stored, allowed_hosts=("a.example", "confirmed.example", "b.example")
    )


def test_a_missing_configured_dockerfile_is_named_as_configured() -> None:
    config = HabitatConfig(dockerfile="./deploy//Dockerfile")

    record = detect_habitat("w1", config, {"Dockerfile"}, None)

    assert record.last_failure == (
        "The configured habitat Dockerfile ./deploy//Dockerfile isn't in the repository at the"
        " base commit."
    )


def test_setup_watch_paths_match_their_git_path_however_spelled() -> None:
    setup = Setup(command=("make",), watch=("./scripts/bootstrap.sh",))

    assert find_habitat_inputs({"scripts/bootstrap.sh"}, None, None, setup) == {
        "scripts/bootstrap.sh"
    }


def test_a_dockerfile_path_matches_its_git_path_and_dockerignore_however_spelled() -> None:
    files = {"deploy/Dockerfil", "deploy/.dockerignore"}

    assert find_habitat_inputs(files, "./deploy//Dockerfil", None, None) == files


DOCUMENTED_INPUT_NAMES = (
    "uv.lock",
    "poetry.lock",
    "Pipfile.lock",
    "requirements-dev.txt",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "go.sum",
    "Gemfile.lock",
    "composer.lock",
    ".tool-versions",
    "mise.toml",
    "rust-toolchain",
    "rust-toolchain.toml",
    ".python-version",
    ".nvmrc",
    "Containerfile",
    "Dockerfile",
)


@pytest.mark.parametrize("name", DOCUMENTED_INPUT_NAMES)
def test_each_documented_input_name_is_an_input_at_the_root(name: str) -> None:
    assert find_habitat_inputs({name}, None, None, None) == {name}


@pytest.mark.parametrize("name", DOCUMENTED_INPUT_NAMES)
def test_each_documented_input_name_is_an_input_nested(name: str) -> None:
    path = f"a/b/{name}"

    assert find_habitat_inputs({path}, None, None, None) == {path}


@pytest.mark.parametrize("path", ["requirements.txt", "py/requirements-test.txt"])
def test_requirements_files_are_inputs_however_suffixed(path: str) -> None:
    assert find_habitat_inputs({path}, None, None, None) == {path}


@pytest.mark.parametrize(
    "path",
    [
        "uv.lock.bak",
        "myuv.lock",
        "requirements.md",
        "a/Dockerfile.dev",
        "uv.lock/x",
        "notes.txt",
        "a/CMakeLists.txt",
        "dev-requirements.txt",
    ],
)
def test_near_misses_of_input_names_are_not_inputs(path: str) -> None:
    assert find_habitat_inputs({path}, None, None, None) == frozenset()


@pytest.mark.parametrize(
    ("current", "stale"),
    [
        (INPUTS, ()),
        ({**INPUTS, "uv.lock": "blob-uv-2"}, ("uv.lock",)),
        ({**INPUTS, "Cargo.lock": "blob-cargo"}, ("Cargo.lock",)),
        ({"uv.lock": "blob-uv", "Containerfile": "blob-cf"}, (".nvmrc",)),
        (
            {"uv.lock": "blob-uv-2", "Containerfile": "blob-cf", "a.lock": "b"},
            (".nvmrc", "a.lock", "uv.lock"),
        ),
    ],
)
def test_stale_inputs_are_those_changed_added_or_removed(
    current: dict[str, str], stale: tuple[str, ...]
) -> None:
    assert find_stale_inputs(PROVEN, {}, current) == stale


LANDED = {**INPUTS, "uv.lock": "blob-uv-2"}
NEVER_BUILT = start_habitat("w1", ORIGIN, ())


@pytest.mark.parametrize(
    ("record", "before", "current", "stale"),
    [
        (PROVEN, {}, INPUTS, ()),
        (PROVEN, INPUTS, LANDED, ("uv.lock",)),
        (replace(PROVEN, state="stale"), LANDED, LANDED, ("uv.lock",)),
        (replace(PROVEN, state="stale"), INPUTS, INPUTS, ()),
        (break_habitat(NEVER_BUILT, "typo"), INPUTS, INPUTS, ()),
        (break_habitat(NEVER_BUILT, "typo"), INPUTS, LANDED, ("uv.lock",)),
        (break_habitat(PROVEN, "failed"), LANDED, LANDED, ()),
        (break_habitat(PROVEN, "failed"), {}, INPUTS, (".nvmrc", "Containerfile", "uv.lock")),
        (NEVER_BUILT, INPUTS, INPUTS, ()),
        (NEVER_BUILT, INPUTS, {**INPUTS, ".nvmrc": "blob-nvm-2"}, (".nvmrc",)),
        (replace(PROVEN, state="building"), LANDED, LANDED, ()),
        (replace(PROVEN, state="proving"), INPUTS, LANDED, ("uv.lock",)),
    ],
)
def test_proven_records_compare_with_their_inputs_and_others_with_the_landings_change(
    record: HabitatRecord,
    before: dict[str, str],
    current: dict[str, str],
    stale: tuple[str, ...],
) -> None:
    assert find_stale_inputs(record, before, current) == stale


@pytest.mark.parametrize(
    ("state", "baseline"),
    [
        ("proven", "proven"),
        ("stale", "proven"),
        ("broken", "landing"),
        ("none", "landing"),
        ("building", "landing"),
        ("proving", "landing"),
    ],
)
def test_only_proven_and_stale_records_are_compared_with_their_own_inputs(
    state: HabitatState, baseline: InputBaseline
) -> None:
    assert choose_input_baseline(replace(PROVEN, state=state)) == baseline


@pytest.mark.parametrize(
    ("setup", "steps"),
    [
        (
            Setup(command=("uv", "sync")),
            (VerificationStep("setup", ("uv", "sync")), LINT, TESTS),
        ),
        (None, (LINT, TESTS)),
    ],
)
def test_the_proof_runs_setup_first_then_the_task_checks(
    setup: Setup | None, steps: tuple[VerificationStep, ...]
) -> None:
    assert choose_proof_steps(setup, [LINT, TESTS]) == ProofSteps(steps)


def test_without_task_checks_the_confirmed_verify_steps_prove_after_setup() -> None:
    setup = Setup(command=("uv", "sync"))
    assert choose_proof_steps(setup, [], [TESTS]) == ProofSteps(
        (VerificationStep("setup", ("uv", "sync")), TESTS)
    )


def test_task_checks_prove_in_place_of_the_confirmed_verify_steps() -> None:
    assert choose_proof_steps(None, [LINT], [TESTS]) == ProofSteps((LINT,))


def test_without_task_checks_there_is_nothing_to_prove_with() -> None:
    assert choose_proof_steps(Setup(command=("uv", "sync")), []) == NoProofSteps(
        "No task checks are configured to prove this habitat; add verification steps to"
        " .orbit/config.toml."
    )


def test_starting_a_build_keeps_the_proven_digests() -> None:
    record = start_building(PROVEN)

    assert record == replace(PROVEN, state="building")
    assert record.slice_digest == "sha256:slice"


def test_starting_a_proof_makes_the_record_proving() -> None:
    assert start_proving(start_building(PROVEN)) == replace(PROVEN, state="proving")


def test_proving_sets_the_new_build_and_clears_the_failure() -> None:
    record = replace(start_proving(PROVEN), last_failure="earlier")
    now = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    build = ProvenBuild(
        habitat_digest="sha256:h2",
        slice_digest="sha256:s2",
        commit="def456",
        inputs={"uv.lock": "blob-uv-2"},
        verify=(LINT, TESTS),
    )

    assert prove(record, build, now) == replace(
        PROVEN,
        habitat_digest="sha256:h2",
        slice_digest="sha256:s2",
        built_at_commit="def456",
        inputs={"uv.lock": "blob-uv-2"},
        verify=(LINT, TESTS),
        proven_at=now,
        state="proven",
        last_failure=None,
    )


def test_breaking_keeps_the_digests_and_the_end_of_a_long_failure() -> None:
    failure = "x" * 9_987 + "the last line"

    record = break_habitat(start_proving(PROVEN), failure)

    assert record.state == "broken"
    assert (record.habitat_digest, record.slice_digest) == ("sha256:habitat", "sha256:slice")
    assert record.last_failure == "… " + failure[-(MAX_LAST_FAILURE_CHARACTERS - 2) :]
    assert len(record.last_failure) == MAX_LAST_FAILURE_CHARACTERS


def test_breaking_keeps_a_short_failure_whole() -> None:
    assert break_habitat(PROVEN, "lint failed").last_failure == "lint failed"


def test_breaking_keeps_a_failure_of_exactly_the_limit_whole() -> None:
    failure = "x" * (MAX_LAST_FAILURE_CHARACTERS - 1) + "y"
    assert break_habitat(PROVEN, failure).last_failure == failure


def test_breaking_cuts_a_failure_one_past_the_limit_to_the_limit() -> None:
    failure = "a" + "x" * MAX_LAST_FAILURE_CHARACTERS
    last_failure = break_habitat(PROVEN, failure).last_failure
    assert last_failure is not None
    assert last_failure.startswith("… ")
    assert len(last_failure) == MAX_LAST_FAILURE_CHARACTERS
    assert last_failure == "… " + failure[-(MAX_LAST_FAILURE_CHARACTERS - 2) :]


def test_marking_stale_keeps_the_digests() -> None:
    assert mark_stale(PROVEN) == replace(PROVEN, state="stale")


DEPLOYED = replace(PROVEN, source="configured", dockerfile_path="deploy/Containerfile")
DEPLOYED_FILES = frozenset({"deploy/Containerfile", CONFIG_PATH})


def deployed_change(changed: tuple[str, ...]) -> LandingChange:
    return LandingChange(
        ChangedFiles(changed),
        start=DetectionView(DEPLOYED_FILES, "deploy/Containerfile"),
        head=DetectionView(DEPLOYED_FILES | set(changed), "deploy/Containerfile"),
    )


@pytest.mark.parametrize(
    ("changed", "record", "refusal"),
    [
        (("deploy/Containerfile",), DEPLOYED, HABITAT_DOCKERFILE_REFUSAL),
        (("src/a.py", "deploy/Containerfile"), DEPLOYED, HABITAT_DOCKERFILE_REFUSAL),
        (("src/a.py",), DEPLOYED, None),
        (("Dockerfile", "deploy/Containerfile.dev", "Containerfile"), DEPLOYED, None),
        (("deploy/.dockerignore", "uv.lock"), DEPLOYED, None),
        ((), DEPLOYED, None),
        (("deploy/Containerfile",), None, None),
    ],
)
def test_a_landing_is_refused_only_when_it_changes_the_habitat_dockerfile(
    changed: tuple[str, ...], record: HabitatRecord | None, refusal: str | None
) -> None:
    assert refuse_habitat_change(deployed_change(changed), record) == refusal


UNDETECTED = replace(PROVEN, dockerfile_path=None)


@pytest.mark.parametrize(
    ("changed", "refusal"),
    [
        (("Containerfile",), HABITAT_DOCKERFILE_REFUSAL),
        (("src/a.py", "Dockerfile"), HABITAT_DOCKERFILE_REFUSAL),
        (("dev/Containerfile",), None),
        (("src/Dockerfile", "src/a.py"), None),
    ],
)
def test_a_landing_with_no_habitat_dockerfile_is_refused_when_it_adds_a_root_one(
    changed: tuple[str, ...], refusal: str | None
) -> None:
    change = LandingChange(ChangedFiles(changed), head=DetectionView(frozenset(changed)))

    assert refuse_habitat_change(change, UNDETECTED) == refusal


@pytest.mark.parametrize(
    "change",
    [
        LandingChange(
            ChangedFiles(
                ("dev/Containerfile", CONFIG_PATH),
                None,
                '[habitat]\ndockerfile = "dev/Containerfile"\n',
            ),
            head=DetectionView(frozenset({"dev/Containerfile", CONFIG_PATH}), "dev/Containerfile"),
        ),
        LandingChange(
            ChangedFiles((CONFIG_PATH,), None, '[habitat]\ntarget = "dev"\n'),
            head=DetectionView(frozenset({CONFIG_PATH})),
        ),
        LandingChange(
            ChangedFiles((CONFIG_PATH,), None, '[habitat]\nallowed_hosts = ["evil.example"]\n'),
            head=DetectionView(frozenset({CONFIG_PATH})),
        ),
    ],
)
def test_a_landing_with_no_habitat_dockerfile_is_refused_when_it_sets_the_habitat_keys(
    change: LandingChange,
) -> None:
    assert refuse_habitat_change(change, UNDETECTED) == HABITAT_CONFIG_REFUSAL


ROOTED = replace(PROVEN, dockerfile_path="Dockerfile")
MISSING = replace(PROVEN, source="configured", dockerfile_path=None)


DEV = "dev/Containerfile"


@dataclass(frozen=True)
class Detected:
    changed: tuple[str, ...]
    start_files: frozenset[str]
    head_files: frozenset[str]
    committed: str | None = None
    opened: str | None = None

    def change(self) -> LandingChange:
        return LandingChange(
            ChangedFiles(self.changed),
            start=DetectionView(self.start_files, self.committed),
            head=DetectionView(self.head_files, self.committed),
        )


@pytest.mark.parametrize(
    ("record", "detected", "refusal"),
    [
        (
            ROOTED,
            Detected(
                ("Containerfile",),
                frozenset({"Dockerfile"}),
                frozenset({"Dockerfile", "Containerfile"}),
            ),
            HABITAT_DOCKERFILE_REFUSAL,
        ),
        (
            ROOTED,
            Detected(
                ("dev/Containerfile",),
                frozenset({"Dockerfile"}),
                frozenset({"Dockerfile", "dev/Containerfile"}),
            ),
            None,
        ),
        (
            ROOTED,
            Detected(
                ("src/a.py",), frozenset({"Dockerfile"}), frozenset({"Dockerfile", "src/a.py"})
            ),
            None,
        ),
        (
            ROOTED,
            Detected(
                ("src/a.py",),
                frozenset({"Dockerfile", "Containerfile"}),
                frozenset({"Dockerfile", "Containerfile", "src/a.py"}),
            ),
            None,
        ),
        (
            DEPLOYED,
            Detected(
                ("src/a.py",),
                frozenset({"Dockerfile", "deploy/Containerfile"}),
                frozenset({"Dockerfile", "deploy/Containerfile", "src/a.py"}),
                opened="deploy/Containerfile",
            ),
            None,
        ),
        (
            MISSING,
            Detected((DEV,), frozenset({CONFIG_PATH}), frozenset({DEV, CONFIG_PATH}), DEV, DEV),
            HABITAT_DOCKERFILE_REFUSAL,
        ),
        (
            MISSING,
            Detected(
                (DEV,),
                frozenset({CONFIG_PATH}),
                frozenset({DEV, CONFIG_PATH}),
                "./dev/Containerfile",
            ),
            HABITAT_DOCKERFILE_REFUSAL,
        ),
        (
            MISSING,
            Detected((DEV,), frozenset({"src/a.py"}), frozenset({DEV, "src/a.py"}), opened=DEV),
            HABITAT_DOCKERFILE_REFUSAL,
        ),
        (
            MISSING,
            Detected(
                ("Dockerfile",),
                frozenset({CONFIG_PATH}),
                frozenset({"Dockerfile", CONFIG_PATH}),
                DEV,
                DEV,
            ),
            None,
        ),
        (
            MISSING,
            Detected(
                ("Containerfile",),
                frozenset({CONFIG_PATH}),
                frozenset({"Containerfile", CONFIG_PATH}),
                DEV,
                DEV,
            ),
            None,
        ),
    ],
)
def test_a_landing_is_refused_when_its_commits_change_which_dockerfile_detection_picks(
    record: HabitatRecord, detected: Detected, refusal: str | None
) -> None:
    assert refuse_habitat_change(detected.change(), record, detected.opened) == refusal


CONFIG = '[habitat]\ndockerfile = "deploy/Containerfile"\nallowed_hosts = ["pypi.org"]\n'


@pytest.mark.parametrize(
    ("config", "configured"),
    [
        (CONFIG, "deploy/Containerfile"),
        ('[habitat]\ntarget = "dev"\n', None),
        ('[checks]\nlint = "ruff"\n', None),
        ("[habitat]\ndockerfile = 3\n", None),
        ("habitat = 1\n", None),
        ("[habitat\n", None),
        (None, None),
    ],
)
def test_the_configured_dockerfile_is_read_from_the_habitat_table(
    config: str | None, configured: str | None
) -> None:
    assert read_configured_dockerfile(config) == configured


@pytest.mark.parametrize(
    ("before", "after", "refusal"),
    [
        (
            CONFIG,
            CONFIG.replace("deploy/Containerfile", "dev/Containerfile"),
            HABITAT_CONFIG_REFUSAL,
        ),
        (CONFIG, CONFIG + 'target = "dev"\n', HABITAT_CONFIG_REFUSAL),
        (
            CONFIG,
            CONFIG.replace('"pypi.org"', '"pypi.org", "evil.example"'),
            HABITAT_CONFIG_REFUSAL,
        ),
        (None, '[habitat]\ndockerfile = "dev/Containerfile"\n', HABITAT_CONFIG_REFUSAL),
        (CONFIG, None, HABITAT_CONFIG_REFUSAL),
        ("[habitat\n", CONFIG, HABITAT_CONFIG_REFUSAL),
        (CONFIG, "habitat = 1\n", HABITAT_CONFIG_REFUSAL),
        (CONFIG, CONFIG + 'inputs = ["tools.txt"]\n', None),
        (CONFIG, CONFIG + "[roles.coder]\nenabled = false\n", None),
        ('[checks]\nlint = "ruff"\n', '[checks]\nlint = "ruff check"\n', None),
        (None, '[checks]\nlint = "ruff"\n', None),
        ("[habitat\n", "[habitat\n", None),
        (None, None, None),
    ],
)
def test_a_landing_is_refused_when_it_changes_the_habitat_keys_of_the_config(
    before: str | None, after: str | None, refusal: str | None
) -> None:
    detected = DetectionView(DEPLOYED_FILES, "deploy/Containerfile")
    change = LandingChange(ChangedFiles((CONFIG_PATH,), before, after), detected, detected)

    assert refuse_habitat_change(change, DEPLOYED) == refusal


def test_a_config_change_with_no_habitat_lands() -> None:
    change = LandingChange(ChangedFiles((CONFIG_PATH,), None, CONFIG))

    assert refuse_habitat_change(change, None) is None


ALL_STATES: tuple[HabitatState, ...] = ("none", "stale", "building", "proving", "proven", "broken")


def test_a_rebuild_with_the_builder_idle_starts_now() -> None:
    assert can_start_rebuild("idle")


def test_a_rebuild_while_the_builder_builds_waits() -> None:
    assert not can_start_rebuild("building")


def test_a_rebuild_for_changed_inputs_names_them() -> None:
    assert word_rebuild_reason((".python-version", "uv.lock")) == (
        "inputs changed: .python-version, uv.lock"
    )


def _with_state(state: HabitatState, dockerfile: str | None = "Containerfile") -> HabitatRecord:
    return replace(start_habitat("w1", ORIGIN, ()), state=state, dockerfile_path=dockerfile)


@pytest.mark.parametrize(
    ("record", "build"),
    [
        (_with_state("none"), True),
        (_with_state("none", None), False),
        (_with_state("stale"), True),
        (_with_state("building"), True),
        (_with_state("proving"), True),
        (_with_state("proven"), False),
        (_with_state("broken"), False),
    ],
)
def test_opening_builds_a_dockerfiles_habitat_unless_proven_or_broken(
    record: HabitatRecord, build: bool
) -> None:
    assert is_built_on_open(record) is build


def test_setup_mounts_the_proof_checkout_writable_and_each_check_as_an_overlay() -> None:
    setup = Setup(command=("uv", "sync"))
    proof = choose_proof_steps(setup, (LINT, TESTS))
    assert isinstance(proof, ProofSteps)
    assert choose_checkout_modes(proof, setup) == ("writable", "overlay", "overlay")


def test_without_setup_every_check_mounts_the_proof_checkout_as_an_overlay() -> None:
    proof = choose_proof_steps(None, (LINT, TESTS))
    assert isinstance(proof, ProofSteps)
    assert choose_checkout_modes(proof, None) == ("overlay", "overlay")


PROXIED = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "NO_PROXY": "orbit-gateway-r1"}


def test_a_proof_container_runs_mapped_on_the_run_network_with_the_mirror_read_only() -> None:
    mounts = ProofMounts("/state/checkouts/w1/proof-1", "/state/mirrors/w1.git", "overlay")
    run = StepRun("w1", "serve-1", convert_megabytes(4096), PROXIED)
    assert build_proof_spec(run, "sha256:slice", mounts) == ContainerSpec(
        image="sha256:slice",
        user="0:0",
        binds=(
            BindMount("/state/checkouts/w1/proof-1", "/state/checkouts/w1/proof-1", "overlay"),
            BindMount("/state/mirrors/w1.git", "/state/mirrors/w1.git", "read-only"),
        ),
        env=PROXIED,
        network=RunNetwork("w1"),
        memory=convert_megabytes(4096),
        labels={"orbit.workspace": "w1", "orbit.started-by": "serve-1"},
        identity="mapped",
        kind="check",
    )


def test_a_proof_container_without_a_memory_limit_has_none() -> None:
    mounts = ProofMounts("/state/checkouts/w1/proof-1", "/state/mirrors/w1.git", "overlay")
    run = StepRun("w1", "serve-1", None)
    assert build_proof_spec(run, "sha256:slice", mounts).memory is None


def test_a_proof_container_asks_for_the_test_podman_as_its_run_does() -> None:
    mounts = ProofMounts("/state/checkouts/w1/proof-1", "/state/mirrors/w1.git", "overlay")
    run = StepRun("w1", "serve-1", None, test_access="test-podman")
    assert build_proof_spec(run, "sha256:slice", mounts).test_access == "test-podman"


def test_a_proof_container_has_the_in_memory_tmp_its_run_has() -> None:
    mounts = ProofMounts("/state/checkouts/w1/proof-1", "/state/mirrors/w1.git", "overlay")
    run = StepRun("w1", "serve-1", None, tmp_size=convert_megabytes(512))
    assert build_proof_spec(run, "sha256:slice", mounts).tmp_size == convert_megabytes(512)


def test_a_proof_container_has_no_in_memory_tmp_by_default() -> None:
    mounts = ProofMounts("/state/checkouts/w1/proof-1", "/state/mirrors/w1.git", "overlay")
    assert build_proof_spec(StepRun("w1", "serve-1", None), "sha256:slice", mounts).tmp_size is None


@pytest.mark.parametrize(
    ("config", "access"),
    [
        (None, "none"),
        (HabitatConfig(), "none"),
        (HabitatConfig(test_podman=True), "test-podman"),
    ],
)
def test_checks_ask_for_the_test_podman_only_when_the_habitat_table_sets_it(
    config: HabitatConfig | None, access: TestAccess
) -> None:
    assert choose_test_access(config) == access


@pytest.mark.parametrize(
    ("config", "size"),
    [
        (None, None),
        (HabitatConfig(), None),
        (HabitatConfig(check_tmp_mb=1024), convert_megabytes(1024)),
    ],
)
def test_checks_get_an_in_memory_tmp_only_when_the_habitat_table_sizes_it(
    config: HabitatConfig | None, size: Memory | None
) -> None:
    assert choose_tmp_size(config) == size


def test_a_failure_names_its_phase_or_step_and_holds_its_output() -> None:
    assert word_failure("Lint", "sh: foo: not found") == "Lint failed:\nsh: foo: not found"
    assert word_failure("Build", "") == "Build failed."


@pytest.mark.parametrize(
    ("phase", "output", "failure"),
    [
        ("build", "no space", "Build failed:\nno space"),
        ("slice", "", "Slice failed."),
        ("prove", "exit 1", "Proof failed:\nexit 1"),
    ],
)
def test_a_phase_failure_names_the_phase(phase: HabitatPhase, output: str, failure: str) -> None:
    assert word_phase_failure(phase, output) == failure


def test_a_record_save_failure_names_the_record_and_the_stores_error() -> None:
    assert (
        word_record_save_failure("disk full") == "The habitat's record couldn't be saved: disk full"
    )


@pytest.mark.parametrize(
    ("record", "activity", "refusal"),
    [
        (_with_state("proven"), "building", HABITAT_BUILD_RUNNING),
        (_with_state("none", None), "building", HABITAT_BUILD_RUNNING),
        (None, "building", HABITAT_BUILD_RUNNING),
        (_with_state("none", None), "idle", NO_HABITAT_DOCKERFILE),
        (None, "idle", NO_HABITAT_DOCKERFILE),
    ],
)
def test_a_build_is_refused_for_the_first_reason_in_priority_order(
    record: HabitatRecord | None, activity: BuildActivity, refusal: HabitatRefusal
) -> None:
    assert check_build(record, activity) == BuildBlocked(refusal)


@pytest.mark.parametrize("state", ALL_STATES)
def test_a_build_with_a_dockerfile_and_none_running_may_start_whatever_the_record_says(
    state: HabitatState,
) -> None:
    record = _with_state(state)
    assert check_build(record, "idle") == record


START = ProofStart("sha256:slice", "abc123", datetime(2026, 12, 13, 12, 0, tzinfo=UTC))
FINISHED = START.started + timedelta(minutes=3)


def test_a_proof_that_passed_has_no_output() -> None:
    proof = end_proof(START, FINISHED, None)
    assert (proof.digest, proof.commit, proof.started, proof.finished) == (
        "sha256:slice",
        "abc123",
        START.started,
        FINISHED,
    )
    assert (proof.outcome, proof.output) == ("passed", "")


def test_a_proof_that_failed_keeps_the_end_of_a_long_failure() -> None:
    failure = "x" * MAX_LAST_FAILURE_CHARACTERS + "the end"
    proof = end_proof(START, FINISHED, failure)
    assert proof.outcome == "failed"
    assert len(proof.output) == MAX_LAST_FAILURE_CHARACTERS
    assert proof.output.endswith("the end")


PROVEN_RECIPE = "recipe:proven"


@pytest.mark.parametrize(
    ("changed", "after", "recipe", "proven", "refusal"),
    [
        (("deploy/Containerfile",), None, PROVEN_RECIPE, {PROVEN_RECIPE}, None),
        ((CONFIG_PATH,), '[habitat]\ntarget = "test"\n', PROVEN_RECIPE, {PROVEN_RECIPE}, None),
        (
            ("deploy/Containerfile",),
            None,
            "recipe:own",
            {PROVEN_RECIPE},
            HABITAT_DOCKERFILE_REFUSAL,
        ),
        (("deploy/Containerfile",), None, None, {PROVEN_RECIPE}, HABITAT_DOCKERFILE_REFUSAL),
        (("deploy/Containerfile",), None, PROVEN_RECIPE, set(), HABITAT_DOCKERFILE_REFUSAL),
        (
            (CONFIG_PATH,),
            '[habitat]\nallowed_hosts = ["evil.example"]\n',
            PROVEN_RECIPE,
            {PROVEN_RECIPE},
            HABITAT_CONFIG_REFUSAL,
        ),
    ],
    ids=[
        "the Dockerfile of a recipe proven for the work",
        "the habitat keys of a recipe proven for the work",
        "a recipe of the coder's own",
        "no recipe read",
        "none proven for the work",
        "allowed hosts beside a proven recipe",
    ],
)
def test_a_landing_may_change_the_recipe_only_to_one_proven_for_its_work(
    changed: tuple[str, ...],
    after: str | None,
    recipe: str | None,
    proven: set[str],
    refusal: str | None,
) -> None:
    detected = DetectionView(DEPLOYED_FILES, "deploy/Containerfile")
    config_after = after if CONFIG_PATH in changed else None
    files = ChangedFiles(changed, None, config_after)
    change = LandingChange(files, detected, detected, recipe)

    assert refuse_habitat_change(change, DEPLOYED, None, frozenset(proven)) == refusal
