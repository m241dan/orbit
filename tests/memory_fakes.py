from orbit.agent.domain.memory import Memory, MemoryWait


def wait_in_bytes(task_id: str | None, free: int, needed: int) -> MemoryWait:
    return MemoryWait(task_id, Memory(bytes=free), Memory(bytes=needed))
