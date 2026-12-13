"""What deleting the coder's checkout of a workspace would lose, as git sees it: uncommitted
changes, stashes, and commits on its ``orbit/coder`` that the main repository's branches, tags
and remotes don't have, or, once the main repository is gone, that the mirror's branches and
tags don't have.

The checkout's own git runs with its config checked and pinned, as ``GitCheckouts`` runs it;
the main repository and the mirror are only read."""

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import TreeFailed
from orbit.agent.domain.purging import word_checkout_losses, word_unchecked_checkout
from orbit.agent.external.git_checkouts import pin_config
from orbit.agent.external.git_tree import BRANCH, find_commit, read_git_lines

_TIPS = ("for-each-ref", "--format=%(objectname)")


async def find_checkout_loss(checkout: Path, main: Path, mirror: Path) -> list[str]:
    """What deleting the coder's checkout at ``checkout`` would lose, a short line each, as
    :func:`word_checkout_losses` words it, its commits counted against the main repository at
    ``main``, or the mirror at ``mirror`` once that's gone; none when it would lose nothing, as
    when it's gone, and a line saying so when git can't tell."""
    if not await asyncio.to_thread(checkout.is_dir):
        return []
    try:
        env = await pin_config(checkout)
        changed = await read_git_lines(checkout, "status", "--porcelain", env=env)
        stashes = await read_git_lines(checkout, "stash", "list", env=env)
        candidates = await _list_past(checkout, await _read_mirror_tips(mirror), env)
        if not await asyncio.to_thread(main.is_dir):
            return word_checkout_losses(
                len(changed), len(stashes), BRANCH, len(candidates), "mirror"
            )
        unlanded = await _find_missing(main, candidates)
    except TreeFailed as exc:
        return word_unchecked_checkout(str(exc))
    return word_checkout_losses(len(changed), len(stashes), BRANCH, len(unlanded), "repository")


async def _read_mirror_tips(mirror: Path) -> list[str]:
    """The commits the mirror at ``mirror``'s branches and tags name; none when it's gone."""
    if not await asyncio.to_thread(mirror.is_dir):
        return []
    return await read_git_lines(mirror, *_TIPS, "refs/heads", "refs/tags")


async def _list_past(checkout: Path, tips: Sequence[str], env: Mapping[str, str]) -> list[str]:
    """The commits on the checkout at ``checkout``'s ``orbit/coder`` that none of ``tips``
    reaches; none when it has no ``orbit/coder``."""
    found = await find_commit(checkout, f"refs/heads/{BRANCH}", env)
    if found is None:
        return []
    return await read_git_lines(
        checkout, "rev-list", "--stdin", feed=_format_revisions([found], tips), env=env
    )


async def _find_missing(main: Path, commits: Sequence[str]) -> list[str]:
    """Those of ``commits`` the main repository at ``main`` doesn't have on a branch, a tag or a
    remote: those it has no object for, and those its refs there don't reach."""
    if not commits:
        return []
    present = await _find_present(main, commits)
    absent = [commit for commit in commits if commit not in present]
    return absent + await _find_unreached(main, [c for c in commits if c in present])


async def _find_present(main: Path, commits: Sequence[str]) -> set[str]:
    """Those of ``commits`` the main repository at ``main`` has an object for."""
    checked = "--batch-check=%(objectname)"
    return set(await read_git_lines(main, "cat-file", checked, feed=_format_revisions(commits)))


async def _find_unreached(main: Path, commits: Sequence[str]) -> list[str]:
    """Those of ``commits``, all in the main repository at ``main``, that none of its branches,
    tags and remotes reach."""
    if not commits:
        return []
    tips = await read_git_lines(main, *_TIPS, "refs/heads", "refs/tags", "refs/remotes")
    unreached = set(
        await read_git_lines(main, "rev-list", "--stdin", feed=_format_revisions(commits, tips))
    )
    return [commit for commit in commits if commit in unreached]


def _format_revisions(included: Sequence[str], excluded: Sequence[str] = ()) -> bytes:
    """What ``git rev-list --stdin`` reads to list what ``included`` reaches but ``excluded``
    doesn't."""
    return "".join(
        [*(f"{commit}\n" for commit in included), *(f"^{c}\n" for c in excluded)]
    ).encode()
