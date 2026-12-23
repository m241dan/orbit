import os
from collections.abc import Mapping


class EnvironmentCredentials:
    def __init__(self, environ: Mapping[str, str] = os.environ) -> None:
        self._environ = environ

    def __call__(self, name: str) -> str | None:
        return self._environ.get(name)
