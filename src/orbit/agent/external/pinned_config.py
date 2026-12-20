"""The config orbit pins for git in a tree whatever works in it can change: a shared checkout,
such as the coder's or a habitat-builder's copy. Its ``.git`` is untrusted, so git there runs
with hooks, fsmonitor, the ssh command, signing, submodule recursion and every filter driver
pinned off."""

from collections.abc import Iterable

PINNED_CONFIG = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.sshCommand", ""),
    ("commit.gpgSign", "false"),
    ("tag.gpgSign", "false"),
    ("gpg.program", "/dev/null"),
    ("gpg.ssh.program", "/dev/null"),
    ("gpg.x509.program", "/dev/null"),
    ("fetch.recurseSubmodules", "false"),
    ("submodule.recurse", "false"),
)
"""The config every git command in an untrusted tree runs with, over everything else's."""
BLANK_FILTER = (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false"))
"""The config, under each filter driver's name, that leaves git nothing of it to run."""


def write_pinned_env(drivers: Iterable[str] = ()) -> dict[str, str]:
    """The environment that gives git :data:`PINNED_CONFIG`, with each of the filter
    ``drivers`` blanked."""
    blanked = [
        (f"filter.{driver}.{key}", value) for driver in drivers for key, value in BLANK_FILTER
    ]
    return write_config_env([*PINNED_CONFIG, *blanked])


def write_config_env(config: Iterable[tuple[str, str]]) -> dict[str, str]:
    """The environment variables that give git ``config``, as command-line config would, even
    for keys ``-c`` can't name."""
    pairs = list(config)
    numbered = (
        item
        for index, (key, value) in enumerate(pairs)
        for item in ((f"GIT_CONFIG_KEY_{index}", key), (f"GIT_CONFIG_VALUE_{index}", value))
    )
    return {"GIT_CONFIG_COUNT": str(len(pairs)), **dict(numbered)}
