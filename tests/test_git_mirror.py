import asyncio
from pathlib import Path

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.mirror_upkeep import ObjectCounts, UpkeepThresholds
from orbit.agent.external.git_mirror import (
    HELD_WORK_REFS,
    PUBLISHED,
    PUBLISHED_HEAD,
    GitMirror,
    find_mirror_path,
    parse_object_counts,
)
from orbit.tracing import AttributeKey, SpanEventName, use_span
from tests.git_repo import commit_file, git
from tests.habitat_fakes import EventSpan
from tests.os_errors import DENIED


def refs(mirror: Path) -> set[str]:
    return set(git(mirror, "for-each-ref", "--format=%(refname)").splitlines())


async def test_sync_makes_a_bare_mirror_of_the_branches_and_tags(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    git(repo, "tag", "v1")
    mirror = Path(await GitMirror(tmp_path / "state", "ws1", str(repo)).sync())

    assert mirror == tmp_path / "state" / "mirrors" / "ws1.git"
    assert git(mirror, "rev-parse", "--is-bare-repository") == "true"
    assert refs(mirror) == {"refs/heads/main", "refs/heads/feature", "refs/tags/v1"}
    assert git(mirror, "config", "gc.auto") == "0"
    assert git(mirror, "config", "--get-all", "remote.origin.fetch").splitlines() == [
        "+refs/heads/*:refs/heads/*",
        "+refs/tags/*:refs/tags/*",
    ]


async def test_sync_again_fetches_new_commits_and_prunes_but_keeps_orbit_refs(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    git(path, "update-ref", "refs/orbit/checkouts/x", "refs/heads/feature")
    commit_file(repo, "b.txt", "two\n", "second")
    git(repo, "branch", "-D", "feature")

    await mirror.sync()

    assert git(path, "rev-parse", "refs/heads/main") == git(repo, "rev-parse", "HEAD")
    assert refs(path) == {"refs/heads/main", "refs/orbit/checkouts/x"}


def hold_work(repo: Path) -> str:
    """Publish a commit on no branch of ``repo`` as the coder's held work, and return it."""
    git(repo, "checkout", "-q", "-b", "held")
    commit_file(repo, "held.txt", "held\n", "Held work")
    held = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", PUBLISHED, held)
    git(repo, "update-ref", PUBLISHED_HEAD, held)
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-q", "-D", "held")
    return held


async def test_sync_fetches_the_held_work_the_coders_checkout_published(
    repo: Path, tmp_path: Path
) -> None:
    held = hold_work(repo)

    path = Path(await GitMirror(tmp_path / "state", "ws1", str(repo)).sync())

    assert refs(path) == {
        "refs/heads/main",
        f"{HELD_WORK_REFS}coder",
        f"{HELD_WORK_REFS}coder-head",
    }
    assert git(path, "cat-file", "-t", held) == "commit"


async def test_a_mirror_made_with_the_old_config_finds_held_work_on_its_next_sync(
    repo: Path, tmp_path: Path
) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    config = git(path, "config", "--get-all", "remote.origin.fetch")
    held = hold_work(repo)

    await mirror.sync()

    assert git(path, "cat-file", "-t", held) == "commit"
    assert git(path, "rev-parse", f"{HELD_WORK_REFS}coder") == held
    assert git(path, "config", "--get-all", "remote.origin.fetch") == config


async def test_sync_prunes_held_work_the_repository_no_longer_publishes(
    repo: Path, tmp_path: Path
) -> None:
    hold_work(repo)
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    git(repo, "update-ref", "-d", PUBLISHED)
    git(repo, "update-ref", "-d", PUBLISHED_HEAD)

    await mirror.sync()

    assert refs(path) == {"refs/heads/main"}


async def test_a_sync_that_cant_fetch_the_held_work_leaves_the_mirror_as_it_was(
    repo: Path, tmp_path: Path
) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    before = git(path, "for-each-ref")
    commit_file(repo, "b.txt", "two\n", "second")
    (repo / ".git" / "refs" / "orbit").mkdir(parents=True)
    (repo / ".git" / "refs" / "orbit" / "coder").write_text(f"{'1' * 40}\n")

    with pytest.raises(TreeFailed, match="git fetch failed"):
        await mirror.sync()

    assert git(path, "for-each-ref") == before


async def test_a_sync_that_cant_update_one_held_ref_updates_none(
    repo: Path, tmp_path: Path
) -> None:
    hold_work(repo)
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    path = Path(await mirror.sync())
    before = git(path, "for-each-ref")
    commit_file(repo, "b.txt", "two\n", "second")
    hold_work(repo)
    (path / HELD_WORK_REFS / "coder-head.lock").write_text("")

    with pytest.raises(TreeFailed, match="git fetch failed"):
        await mirror.sync()

    assert git(path, "for-each-ref") == before


async def test_sync_refuses_a_workspace_id_that_isnt_one_segment(
    repo: Path, tmp_path: Path
) -> None:
    with pytest.raises(TreeFailed, match="can't name a mirror"):
        await GitMirror(tmp_path / "state", "../x", str(repo)).sync()

    assert not (tmp_path / "state").exists()


async def test_a_mirror_that_cant_be_put_in_place_leaves_nothing_half_made(
    repo: Path, tmp_path: Path
) -> None:
    mirrors = tmp_path / "state" / "mirrors"
    mirrors.mkdir(parents=True)
    (mirrors / "ws1.git").write_text("in the way")

    with pytest.raises(TreeFailed, match="Couldn't make the mirror"):
        await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()

    assert [path.name for path in mirrors.iterdir()] == ["ws1.git"]


async def test_a_mirror_with_nowhere_to_go_raises_tree_failed(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "state").write_text("not a directory")

    with pytest.raises(TreeFailed, match="Couldn't make a mirror in"):
        await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()


async def test_a_mirror_in_a_directory_it_cant_write_names_it_once_with_the_bare_reason(
    repo: Path, tmp_path: Path
) -> None:
    mirrors = tmp_path / "state" / "mirrors"
    mirrors.mkdir(parents=True)
    mirrors.chmod(0o500)
    try:
        with pytest.raises(TreeFailed) as failed:
            await GitMirror(tmp_path / "state", "ws1", str(repo)).sync()
    finally:
        mirrors.chmod(0o700)
    assert str(failed.value) == f"Couldn't make a mirror in {mirrors}: {DENIED}"


async def test_a_failed_fetch_raises_tree_failed(tmp_path: Path) -> None:
    with pytest.raises(TreeFailed, match="git fetch failed"):
        await GitMirror(tmp_path / "state", "ws1", str(tmp_path / "missing")).sync()


async def test_two_syncs_of_a_fresh_mirror_together_both_succeed(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "branch", "feature")
    state = tmp_path / "state"
    first, second = (GitMirror(state, "ws1", str(repo)) for _ in range(2))

    paths = await asyncio.gather(first.sync(), second.sync())

    assert list(paths) == [str(state / "mirrors" / "ws1.git")] * 2
    assert refs(first.path) == {"refs/heads/main", "refs/heads/feature"}


async def test_find_mirror_path_gives_where_the_mirror_is_made(repo: Path, tmp_path: Path) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    made = Path(await mirror.sync())

    assert find_mirror_path(tmp_path / "state", "ws1") == mirror.path == made


@pytest.mark.parametrize("workspace_id", ["a/b", "..", "", "."])
def test_find_mirror_path_gives_none_for_an_id_that_isnt_one_segment(
    workspace_id: str, tmp_path: Path
) -> None:
    assert find_mirror_path(tmp_path, workspace_id) is None


def count_objects(mirror: Path) -> ObjectCounts:
    return parse_object_counts(git(mirror, "count-objects", "-v"))


def commit_files(repo: Path, count: int, prefix: str) -> None:
    for number in range(count):
        commit_file(repo, f"{prefix}{number}.txt", f"{prefix} {number}\n", f"{prefix} {number}")


async def test_a_mirror_within_its_thresholds_is_left_unpacked(repo: Path, tmp_path: Path) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo))
    await mirror.sync()
    commit_files(repo, 3, "more")

    await mirror.sync()

    assert count_objects(mirror.path).loose > 0
    assert count_objects(mirror.path).packs == 0


async def test_upkeep_packs_loose_objects_past_the_threshold_and_keeps_borrowed_commits(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "checkout", "-q", "-b", "gone")
    commit_file(repo, "gone.txt", "gone\n", "Gone")
    gone = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo), UpkeepThresholds(loose=20))
    await mirror.sync()
    checkout = tmp_path / "checkout"
    git(tmp_path, "clone", "-q", "--shared", str(mirror.path), str(checkout))
    borrowed = git(checkout, "rev-list", "--all")
    git(repo, "branch", "-q", "-D", "gone")
    await mirror.sync()
    loose_before = count_objects(mirror.path).loose
    commit_files(repo, 8, "more")

    await mirror.sync()

    assert gone not in git(mirror.path, "for-each-ref", "--format=%(objectname)")
    assert 0 < loose_before <= 20
    assert count_objects(mirror.path).loose == 0
    assert (mirror.path / "objects" / "pack" / "multi-pack-index").is_file()
    assert git(checkout, "rev-list", "--all") == borrowed
    assert git(checkout, "cat-file", "-t", gone) == "commit"
    git(checkout, "fsck", "--connectivity-only", "--no-dangling")


async def test_upkeep_rolls_packs_past_the_threshold_together(repo: Path, tmp_path: Path) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo), UpkeepThresholds(packs=2))
    await mirror.sync()
    git(mirror.path, "config", "fetch.unpackLimit", "1")
    for round_number in range(2):
        commit_files(repo, 1, f"round{round_number}-")
        await mirror.sync()
    packs_before = count_objects(mirror.path).packs
    commit_files(repo, 1, "last")

    await mirror.sync()

    assert packs_before == 2
    assert count_objects(mirror.path).packs == 1
    assert git(mirror.path, "rev-parse", "refs/heads/main") == git(repo, "rev-parse", "HEAD")
    git(mirror.path, "fsck", "--connectivity-only", "--no-dangling")


async def test_a_failed_upkeep_is_recorded_and_leaves_the_sync_as_it_was(
    repo: Path, tmp_path: Path
) -> None:
    mirror = GitMirror(tmp_path / "state", "ws1", str(repo), UpkeepThresholds(loose=0))
    await mirror.sync()
    git(mirror.path, "config", "repack.writeBitmaps", "notabool")
    commit_file(repo, "b.txt", "two\n", "second")
    span = EventSpan("sync")

    with use_span(span):
        path = await mirror.sync()

    assert path == str(mirror.path)
    assert git(mirror.path, "rev-parse", "refs/heads/main") == git(repo, "rev-parse", "HEAD")
    [(name, attributes)] = span.events
    assert name == SpanEventName.MIRROR_UPKEEP_FAILED
    assert "repack.writebitmaps" in str(attributes[AttributeKey.ERROR_MESSAGE])


def test_parse_object_counts_reads_the_loose_objects_and_packs() -> None:
    text = "count: 12\nsize: 48\nin-pack: 30\npacks: 2\nsize-pack: 9\nprune-packable: 0\n"

    assert parse_object_counts(text) == ObjectCounts(loose=12, packs=2)


@pytest.mark.parametrize("text", ["", "count: 12\n", "count: many\npacks: 2\n"])
def test_parse_object_counts_refuses_output_without_both_counts(text: str) -> None:
    with pytest.raises(TreeFailed, match="no object counts"):
        parse_object_counts(text)
