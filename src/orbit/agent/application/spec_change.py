from collections.abc import Awaitable, Callable, Mapping, Sequence

from orbit.agent.application.carried_proofs import ProofsUnread
from orbit.agent.application.ports import TreeFiles
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.proofs import StoredProof, list_spec_candidates
from orbit.agent.domain.spec_folder import SpecChange, find_spec_changes, refuse_spec_change

type SpecWork = str | Mapping[str, str | None]
"""The work a spec change is read of: the tree or commit it's at, or the texts of the paths it
changed, ``None`` for one it deleted."""


async def read_spec_change(
    tree: TreeFiles,
    configured: str | None,
    guard: str,
    compared: tuple[str, SpecWork],
    changed: Sequence[str],
) -> SpecChange:
    """The :class:`SpecChange` of work that ``changed`` those paths, with the spec folder
    ``configured``: the folder's candidates listed at the ``guard`` tree, and the changed paths
    under them and the config read at the base and the work ``compared``, each only when changed.
    Raises :class:`TreeFailed` when git can't list or read them."""
    base, work = compared
    under = find_spec_changes(changed, configured)
    configs = await _read_configs(tree, compared) if CONFIG_PATH in changed else (None, None)
    if not under:
        return SpecChange(tuple(changed), *configs)
    listed = await tree.list_tracked_under(guard, list_spec_candidates(configured))
    texts = await _read_work(tree, work, under)
    at_base = await tree.read_blobs(base, under)
    return SpecChange(tuple(changed), *configs, tuple(listed), texts, at_base)


ReadSession = Callable[[], Awaitable[Sequence[StoredProof] | ProofsUnread]]
"""The session's proofs, or why they can't be read, in the caller's own words."""


async def judge_spec_change(
    change: SpecChange,
    configured: str | None,
    proofs: Sequence[StoredProof],
    read_session: ReadSession,
    agreed: Mapping[str, str | None],
) -> str | None:
    """Why work that made ``change`` is refused, as :func:`refuse_spec_change` judges it, reading
    the session's proofs through ``read_session`` only when the change has spec work and
    ``proofs`` are carried; when they can't be read, the reason ``read_session`` gives."""
    session = await read_session() if proofs and change.work else ()
    if isinstance(session, ProofsUnread):
        return session.reason
    return refuse_spec_change(change, configured, proofs, session, agreed)


async def _read_configs(
    tree: TreeFiles, compared: tuple[str, SpecWork]
) -> tuple[str | None, str | None]:
    base, work = compared
    before = await tree.read_blobs(base, [CONFIG_PATH])
    after = await _read_work(tree, work, [CONFIG_PATH])
    return before.get(CONFIG_PATH), after[CONFIG_PATH]


async def _read_work(
    tree: TreeFiles, work: SpecWork, paths: Sequence[str]
) -> dict[str, str | None]:
    found = await tree.read_blobs(work, paths) if isinstance(work, str) else work
    return {path: found.get(path) for path in paths}
