from typing import Literal

Readiness = Literal["pass", "read_only", "starting", "shutting_down", "storage_halted"]


def readiness(*, accepting: bool, stopping: bool, halted: bool, read_only: bool) -> Readiness:
    if stopping:
        return "shutting_down"
    if not accepting:
        return "starting"
    if halted:
        return "storage_halted"
    return "read_only" if read_only else "pass"


def ready_answer(state: Readiness) -> tuple[int, dict[str, str]]:
    if state == "pass":
        return 200, {"status": "pass"}
    if state == "read_only":
        return 200, {"status": "warn", "output": state}
    return 503, {"status": "fail", "output": state}
