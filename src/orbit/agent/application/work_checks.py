import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from orbit.agent.application.ports import (
    CheckoutFailed,
    Checkouts,
    ChecksUnreadable,
    CoderTree,
    CopyChanges,
    CopyFileReadFailed,
    FilesTooLarge,
    LoadChecks,
    TreeFailed,
)
from orbit.agent.domain.added_checks import (
    MAX_CONFIG_BYTES,
    NO_ADDED_CHECKS,
    ChecksUnloadable,
    WorkChecks,
    find_added_checks,
    list_configured_steps,
    word_config_too_large,
    word_config_unread,
)
from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks


@dataclass(frozen=True)
class WorkCheckReader:
    """Reads the checks the work in one of ``checkouts`` adds or edits in its config, against
    the config of the commit it shares with the base of ``tree``, loading each config with
    ``load``, or against the checks ``configured`` now when that commit's config doesn't
    load."""

    tree: CoderTree
    checkouts: Checkouts
    load: LoadChecks
    configured: Callable[[], ConfiguredChecks]

    async def read(self, root: str) -> WorkChecks:
        """The checks the work in the checkout at ``root`` adds or edits, none when it leaves
        the config as the commit it shares with the base has it; unloadable, naming git's
        failure, when git can't read the work's config or that commit's. Raises
        :class:`CheckoutFailed` when git can't find the base, sync the mirror or list what the
        work changed, before anything tells whether it changed the config."""
        changes = await self._read_changes(root)
        if not isinstance(changes, CopyChanges):
            return changes
        text = changes.files.get(CONFIG_PATH)
        if text is None:
            return NO_ADDED_CHECKS
        try:
            return await self._compare(root, text, changes.start)
        except TreeFailed as exc:
            return ChecksUnloadable(word_config_unread(str(exc)))

    async def _read_changes(self, root: str) -> CopyChanges | ChecksUnloadable:
        try:
            base = await self.tree.base_commit()
            changes = await self.checkouts.read_files(root, base, (CONFIG_PATH,), MAX_CONFIG_BYTES)
        except CopyFileReadFailed as exc:
            return ChecksUnloadable(word_config_unread(str(exc)))
        except TreeFailed as exc:
            raise CheckoutFailed(str(exc)) from exc
        if isinstance(changes, FilesTooLarge):
            return ChecksUnloadable(word_config_too_large(changes.size))
        return changes

    async def _compare(self, root: str, text: str, start: str) -> WorkChecks:
        try:
            work = await asyncio.to_thread(self.load, root, text)
        except ChecksUnreadable as exc:
            return ChecksUnloadable(str(exc))
        started = await self._load_started(root, start)
        return find_added_checks(list_configured_steps(started), list_configured_steps(work))

    async def _load_started(self, root: str, start: str) -> ConfiguredChecks:
        text = await self.checkouts.read_committed_file(root, start, CONFIG_PATH, MAX_CONFIG_BYTES)
        if isinstance(text, FilesTooLarge):
            return self.configured()
        try:
            return await asyncio.to_thread(self.load, root, text or "")
        except ChecksUnreadable:
            return self.configured()


async def read_no_work_checks(root: str) -> WorkChecks:
    return NO_ADDED_CHECKS
