from dataclasses import dataclass
from typing import NewType

from orbit.wording import counted, join_in_words

Bytes = NewType("Bytes", int)

GIB = 2**30

ADVICE = "Set each build and test step's parallelism to fit it."


@dataclass(frozen=True)
class Machine:
    cpus: int | None = None
    memory: Bytes | None = None


def describe_machine(machine: Machine) -> str:
    facts = tuple(
        fact for fact in (_describe_cpus(machine.cpus), _describe_memory(machine.memory)) if fact
    )
    return f"This machine: {join_in_words(facts)}. {ADVICE}" if facts else ""


def append_machine_line(text: str, machine: Machine) -> str:
    machine_line = describe_machine(machine)
    return f"{text}\n\n{machine_line}" if machine_line else text


def _describe_cpus(cpus: int | None) -> str:
    if cpus is None:
        return ""
    return counted(cpus, "CPU")


def _describe_memory(memory: Bytes | None) -> str:
    return "" if memory is None else f"{memory / GIB:.1f} GiB of memory"
