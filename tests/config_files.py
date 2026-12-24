import re
from pathlib import Path

KEY_LINE = re.compile(r"# (\[|[a-z_]+ = )")


def write_credentials(config_dir: Path, text: str, mode: int = 0o600) -> Path:
    path = config_dir / "credentials.toml"
    path.write_text(text)
    path.chmod(mode)
    return path


def uncomment_keys(text: str) -> str:
    return "\n".join(
        line.removeprefix("# ") if KEY_LINE.match(line) else line for line in text.splitlines()
    )
