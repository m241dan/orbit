CHECKER_ROLE = "checker"

KEPT_PREFIX = "kept-"


def name_kept_directory(set_name: str) -> str:
    return f"{KEPT_PREFIX}{set_name}"
