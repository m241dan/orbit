from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

FLUSH_WAIT = timedelta(seconds=5)


@dataclass(frozen=True)
class TelemetryRun:
    namespace: str
    config_dir: Path
    state_dir: Path
    environ: Mapping[str, str]
