import pytest

from orbit.agent.application.ports import CheckoutFailed, TreeFailed
from orbit.agent.application.work_checks import WorkCheckReader
from orbit.agent.domain.added_checks import (
    MAX_CONFIG_BYTES,
    NO_ADDED_CHECKS,
    AddedChecks,
    ChecksUnloadable,
    WorkChecks,
)
from orbit.agent.domain.checks import CONFIG_PATH
from tests.added_check_rig import SMOKE, TYPES, write_config
from tests.agent_fakes import FakeTree, load_project_checks
from tests.habitat_fakes import FakeCheckouts

LIVE = load_project_checks(FakeTree.path, write_config(SMOKE, TYPES))


async def read_or_fail(reader: WorkCheckReader) -> WorkChecks | TreeFailed:
    try:
        return await reader.read(FakeTree.path)
    except TreeFailed as exc:
        return exc


def reader_of(checkouts: FakeCheckouts, tree: FakeTree | None = None) -> WorkCheckReader:
    return WorkCheckReader(tree or FakeTree(), checkouts, load_project_checks, lambda: LIVE)


def work_writing(text: str, started: str | None) -> FakeCheckouts:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[FakeTree.path] = {CONFIG_PATH: text}
    held = {} if started is None else {CONFIG_PATH: started}
    checkouts.commit_files = lambda commit: held if commit == FakeTree.base else {}
    return checkouts


async def test_work_adding_a_step_to_the_config_it_started_from_adds_only_that_step() -> None:
    checkouts = work_writing(write_config(SMOKE, TYPES), write_config(SMOKE))

    assert await reader_of(checkouts).read(FakeTree.path) == AddedChecks((TYPES,), ())
    assert checkouts.committed_reads == [FakeTree.base]


async def test_work_started_where_no_config_was_adds_every_step_it_writes() -> None:
    checkouts = work_writing(write_config(SMOKE), None)

    assert await reader_of(checkouts).read(FakeTree.path) == AddedChecks((SMOKE,), ())


async def test_a_started_config_past_the_cap_compares_with_the_live_checks() -> None:
    checkouts = work_writing(write_config(SMOKE, TYPES), "#" * (MAX_CONFIG_BYTES + 1))

    assert await reader_of(checkouts).read(FakeTree.path) == NO_ADDED_CHECKS


async def test_a_started_config_that_doesnt_load_compares_with_the_live_checks() -> None:
    checkouts = work_writing(write_config(SMOKE, TYPES), "[[verification.steps]\n")

    assert await reader_of(checkouts).read(FakeTree.path) == NO_ADDED_CHECKS


async def test_work_git_cant_read_is_unloadable_naming_gits_failure() -> None:
    checkouts = work_writing(write_config(SMOKE, TYPES), write_config(SMOKE))
    checkouts.copy_read_failure = "fatal: bad object"

    work = await read_or_fail(reader_of(checkouts))

    assert work == ChecksUnloadable("git couldn't read it: fatal: bad object")


class UnreadableStart(FakeCheckouts):
    async def read_committed_file(
        self, path: str, commit: str, name: str, max_bytes: int
    ) -> str | None:
        raise TreeFailed("fatal: missing blob")


async def test_a_started_config_git_cant_read_is_unloadable_naming_gits_failure() -> None:
    checkouts = UnreadableStart()
    checkouts.copy_changes[FakeTree.path] = {CONFIG_PATH: write_config(SMOKE)}

    work = await read_or_fail(reader_of(checkouts))

    assert work == ChecksUnloadable("git couldn't read it: fatal: missing blob")


async def test_a_base_git_cant_find_is_orbits_failure_not_the_configs() -> None:
    tree = FakeTree()
    tree.failures["base_commit"] = TreeFailed("fatal: bad revision")

    with pytest.raises(CheckoutFailed, match="fatal: bad revision"):
        await reader_of(work_writing(write_config(SMOKE), None), tree).read(FakeTree.path)


async def test_a_mirror_that_cant_sync_is_orbits_failure_not_the_configs() -> None:
    checkouts = FakeCheckouts()
    checkouts.read_failure = "fatal: cannot lock ref 'refs/heads/main'"

    with pytest.raises(CheckoutFailed, match="cannot lock ref"):
        await reader_of(checkouts).read(FakeTree.path)
