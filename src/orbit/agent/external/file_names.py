import os


def file_names(path: str) -> tuple[str, ...]:
    try:
        with os.scandir(path) as entries:
            return tuple(entry.name for entry in entries if entry.is_file())
    except OSError:
        return ()
