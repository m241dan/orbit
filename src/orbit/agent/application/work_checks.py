import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from orbit.agent.application.ports import (
    Checkouts,
    ChecksUnreadable,
    CoderTree,
    FilesTooLarge,
    LoadChecks,
)
from orbit.agent.domain.added_checks import (
    MAX_CONFIG_BYTES,
    NO_ADDED_CHECKS,
    ChecksUnloadable,
    WorkChecks,
    find_added_checks,
    list_configured_steps,
    word_config_too_large,
)
from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks


@dataclass(frozen=True)
class WorkCheckReader:
    """Reads the checks the work in one of ``checkouts`` adds or edits in its config, against
    the base of ``tree`` and the checks ``configured`` now, loading a changed config with
    ``load``."""

    tree: CoderTree
    checkouts: Checkouts
    load: LoadChecks
    configured: Callable[[], ConfiguredChecks]

    async def read(self, root: str) -> WorkChecks:
        """The checks the work in the checkout at ``root`` adds or edits, none when it leaves
        the config as the commit it shares with the base has it. Raises :class:`TreeFailed`
        when git can't read the work's config."""
        base = await self.tree.base_commit()
        changes = await self.checkouts.read_files(root, base, (CONFIG_PATH,), MAX_CONFIG_BYTES)
        if isinstance(changes, FilesTooLarge):
            return ChecksUnloadable(word_config_too_large(changes.size))
        text = changes.files.get(CONFIG_PATH)
        if text is None:
            return NO_ADDED_CHECKS
        try:
            work = await asyncio.to_thread(self.load, root, text)
        except ChecksUnreadable as exc:
            return ChecksUnloadable(str(exc))
        return find_added_checks(
            list_configured_steps(self.configured()), list_configured_steps(work)
        )


async def read_no_work_checks(root: str) -> WorkChecks:
    return NO_ADDED_CHECKS
