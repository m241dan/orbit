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
BLANK_FILTER = (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false"))


def write_pinned_env(drivers: Iterable[str] = ()) -> dict[str, str]:
    blanked = [
        (f"filter.{driver}.{key}", value) for driver in drivers for key, value in BLANK_FILTER
    ]
    return write_config_env([*PINNED_CONFIG, *blanked])


def write_config_env(config: Iterable[tuple[str, str]]) -> dict[str, str]:
    pairs = list(config)
    numbered = (
        item
        for index, (key, value) in enumerate(pairs)
        for item in ((f"GIT_CONFIG_KEY_{index}", key), (f"GIT_CONFIG_VALUE_{index}", value))
    )
    return {"GIT_CONFIG_COUNT": str(len(pairs)), **dict(numbered)}
