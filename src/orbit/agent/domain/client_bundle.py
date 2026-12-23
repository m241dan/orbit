from dataclasses import dataclass

import tomlkit

from orbit.protocol.transport import netloc

BUNDLE_HOME = "~/.config/orbit/certs"

REMOTE_FILE = "remote.toml"

_REMOTE_NOTE = (
    "# Add these lines to ~/.config/orbit/config.toml, then connect with orbit-tui chat --remote"
    " {name}.\n"
)


@dataclass(frozen=True)
class BundledFile:
    name: str
    text: str
    private: bool = False


def bundle_directory(name: str) -> str:
    return f"{BUNDLE_HOME}/{name}"


def bundle_url(server_name: str, port: int) -> str:
    return f"wss://{netloc(server_name, port)}"


def is_bundle_url(url: str) -> bool:
    return url.startswith("wss://")


def client_bundle(
    name: str, ca: str, certificate: str, key: str, url: str
) -> tuple[BundledFile, ...]:
    files = (
        BundledFile("ca.pem", ca),
        BundledFile(f"{name}.pem", certificate),
        BundledFile(f"{name}-key.pem", key, private=True),
    )
    directory = bundle_directory(name)
    remote = {"url": url} | {
        setting: f"{directory}/{file.name}"
        for setting, file in zip(("ca", "cert", "key"), files, strict=True)
    }
    lines = tomlkit.dumps({"remotes": {name: remote}})
    return (*files, BundledFile(REMOTE_FILE, _REMOTE_NOTE.format(name=name) + lines))
