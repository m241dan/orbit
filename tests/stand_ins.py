from pathlib import Path

STAND_IN = "#!/bin/sh\nexit 1\n"


def stand_in(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(STAND_IN)
    path.chmod(0o755)
    return path


def plant_directories(root: Path) -> None:
    (root / "b" / ".git").mkdir(parents=True)
    (root / "a").mkdir()
    (root / ".hidden").mkdir()
    (root / "notes.txt").write_text("")
    (root / "l").symlink_to("a")
