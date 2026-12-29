import asyncio
from dataclasses import dataclass
from pathlib import PurePath

from orbit.agent.application.ports import (
    Checkouts,
    FindingsUnread,
    ReadFindingsFolder,
    TreeFailed,
)
from orbit.agent.domain.background_findings import FINDINGS_FOLDER, NO_FINDINGS, FindingsRead
from orbit.agent.domain.checker_agents import name_kept_directory


@dataclass(frozen=True)
class KeptFindings:
    """Reads the findings folder in a background set's kept folder among ``checkouts``, as
    :data:`~orbit.agent.application.ports.ReadFindings` says, through ``read_folder`` off the
    event loop."""

    checkouts: Checkouts
    read_folder: ReadFindingsFolder

    async def __call__(self, workspace_id: str, set_name: str) -> FindingsRead:
        try:
            kept = await self.checkouts.keep_directory(workspace_id, name_kept_directory(set_name))
        except TreeFailed as error:
            raise FindingsUnread(str(error)) from error
        return await asyncio.to_thread(self.read_folder, str(PurePath(kept, FINDINGS_FOLDER)))


async def read_no_findings(_workspace_id: str, _set_name: str) -> FindingsRead:
    return NO_FINDINGS
