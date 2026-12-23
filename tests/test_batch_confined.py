"""Starting a batch on a server with a browsable root: each path it names, entry or hub, must
be absolute and inside the root once ``..`` and symlinks are resolved, its repository's top
level too, and the hub a repository, or the batch is refused as invalid, kept and told to no
one; a ``file://`` entry's path must be inside the root too, and remote URLs are accepted
as they are."""

from pathlib import Path

from orbit.agent.application.browsing import Browsing
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.external.directory_lister import DirectoryLister
from orbit.protocol import INVALID, BatchChanged, CommandAccepted, Event, StartBatch
from orbit.protocol.batches import BatchSpec
from tests.batch_fakes import STAGES, FakeBatchStore
from tests.connection_helpers import say, taken
from tests.plane_fakes import FakeSource, payloads, refused, welcomed, workspace


def confined(root: Path, store: FakeBatchStore, source: FakeSource | None = None) -> ControlPlane:
    """A control plane browsable within ``root``, keeping batches in ``store``, reading paths
    from ``source``, a fake source unless given."""
    return ControlPlane(
        [workspace("a")],
        workspaces=source or FakeSource(),
        browsing=Browsing(DirectoryLister(), str(root), str(root)),
        parts=PlaneParts(batches=store),
    )


def batch(*repos: str, hub: str | None = None) -> BatchSpec:
    """The batch ``bug-sweep`` over ``repos``, handing off to ``hub``, if given."""
    return BatchSpec(name="bug-sweep", repos=repos, stages=STAGES, hub=hub)


async def started(plane: ControlPlane, spec: BatchSpec) -> list[Event]:
    """What a connection to ``plane`` is told on starting ``spec``, once ``plane`` is closed."""
    connection = await welcomed(plane)
    await say(connection, "start", StartBatch(spec=spec))
    told = payloads(taken(connection))
    await plane.close()
    return told


def root_of(tmp_path: Path) -> Path:
    """The browsable root in ``tmp_path``, with the directory ``one`` in it."""
    root = tmp_path / "root"
    (root / "one").mkdir(parents=True)
    return root.resolve()


async def test_a_relative_entry_is_refused_as_invalid_and_not_kept(tmp_path: Path) -> None:
    store = FakeBatchStore()

    told = await started(confined(root_of(tmp_path), store), batch("one"))

    message = "one isn't an absolute path; give the absolute path to it."
    assert told == [refused("start", INVALID, message)]
    assert store.kept == {}


async def test_an_entry_outside_the_root_is_refused_as_invalid(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()

    told = await started(confined(root, store), batch(str(root / "one"), "/etc"))

    assert told == [refused("start", INVALID, f"/etc is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_an_entry_getting_out_through_dot_dot_is_refused(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    (tmp_path / "other").mkdir()
    store = FakeBatchStore()
    escaping = f"{root}/one/../../other"

    told = await started(confined(root, store), batch(escaping))

    assert told == [refused("start", INVALID, f"{escaping} is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_an_entry_getting_out_through_a_symlink_is_refused(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    (tmp_path / "other").mkdir()
    (root / "link").symlink_to(tmp_path / "other")
    store = FakeBatchStore()
    link = str(root / "link")

    told = await started(confined(root, store), batch(link))

    assert told == [refused("start", INVALID, f"{link} is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_an_entry_whose_repository_reaches_above_the_root_is_refused(
    tmp_path: Path,
) -> None:
    root = root_of(tmp_path)
    source = FakeSource()
    entry = str(root / "one")
    source.facts[entry] = PathFacts(kind="repository", resolved=str(tmp_path))
    store = FakeBatchStore()

    told = await started(confined(root, store, source), batch(entry))

    message = f"{tmp_path} is outside the browsable root {root}."
    assert told == [refused("start", INVALID, message)]
    assert store.kept == {}


async def test_a_hub_outside_the_root_is_refused_as_invalid(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()

    told = await started(confined(root, store), batch(str(root / "one"), hub="/root/x"))

    assert told == [refused("start", INVALID, f"/root/x is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_a_hub_inside_the_root_that_isnt_a_repository_is_refused(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    hub = str(root / "hub")
    source = FakeSource()
    source.facts[hub] = PathFacts(kind="not_repository", resolved=hub)
    store = FakeBatchStore()

    told = await started(confined(root, store, source), batch(str(root / "one"), hub=hub))

    assert told == [refused("start", INVALID, f"The hub {hub} isn't a git repository.")]
    assert store.kept == {}


async def test_a_batch_inside_the_root_with_a_repository_hub_is_accepted(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()
    spec = batch(str(root / "one"), "https://example.com/two.git", hub=str(root / "hub"))

    told = await started(confined(root, store), spec)

    assert told == [
        BatchChanged(batch=store.kept["bug-sweep"]),
        CommandAccepted(command_id="start"),
    ]
    assert store.kept["bug-sweep"].spec == spec


async def test_a_file_url_outside_the_root_is_refused_as_invalid(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()

    told = await started(confined(root, store), batch("file:///etc"))

    assert told == [refused("start", INVALID, f"/etc is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_a_percent_encoded_file_url_decoding_outside_the_root_is_refused(
    tmp_path: Path,
) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()
    url = f"file://{root}/one/%2E%2E/%2E%2E/other"

    told = await started(confined(root, store), batch(url))

    message = f"{root}/one/../../other is outside the browsable root {root}."
    assert told == [refused("start", INVALID, message)]
    assert store.kept == {}


async def test_a_file_url_with_a_host_outside_the_root_is_refused(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()

    told = await started(confined(root, store), batch("file://localhost/etc"))

    assert told == [refused("start", INVALID, f"/etc is outside the browsable root {root}.")]
    assert store.kept == {}


async def test_a_file_url_inside_the_root_and_a_remote_url_are_accepted(tmp_path: Path) -> None:
    root = root_of(tmp_path)
    store = FakeBatchStore()
    spec = batch(f"file://{root}/one", "ssh://git@example.com/two.git")

    told = await started(confined(root, store), spec)

    assert told == [
        BatchChanged(batch=store.kept["bug-sweep"]),
        CommandAccepted(command_id="start"),
    ]
    assert store.kept["bug-sweep"].spec == spec
