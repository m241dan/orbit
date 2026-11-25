"""The machine orbit runs on, as the planner hears it with the verification steps and a trigger's
``{checks}`` tells it: how many CPUs the process may use and how much memory there is, either
unknown where it can't be read."""

from dataclasses import dataclass
from typing import NewType

from orbit.wording import join_in_words

Bytes = NewType("Bytes", int)
"""A size in bytes."""

GIB = 2**30
"""The bytes in a GiB."""

ADVICE = "Set each build and test step's parallelism to fit it."
"""What the machine line asks of the agent told it."""


@dataclass(frozen=True)
class Machine:
    """The machine's size: the ``cpus`` the process may use and its physical ``memory``, each
    none when it couldn't be read."""

    cpus: int | None = None
    memory: Bytes | None = None


def describe_machine(machine: Machine) -> str:
    """The line telling an agent ``machine``'s size and to fit parallelism to it, naming
    what's known of it, as ``4 CPUs and 7.6 GiB of memory``; empty when nothing is."""
    facts = tuple(
        fact for fact in (_describe_cpus(machine.cpus), _describe_memory(machine.memory)) if fact
    )
    return f"This machine: {join_in_words(facts)}. {ADVICE}" if facts else ""


def append_machine_line(text: str, machine: Machine) -> str:
    """``text``, then ``machine``'s line (see :func:`describe_machine`) after a blank line, when
    any of the machine is known; ``text`` alone when nothing is."""
    machine_line = describe_machine(machine)
    return f"{text}\n\n{machine_line}" if machine_line else text


def _describe_cpus(cpus: int | None) -> str:
    """The count of ``cpus``, as ``4 CPUs`` or ``1 CPU``; empty when unknown."""
    if cpus is None:
        return ""
    return f"{cpus} CPU" if cpus == 1 else f"{cpus} CPUs"


def _describe_memory(memory: Bytes | None) -> str:
    """``memory`` in GiB to one decimal, as ``7.6 GiB of memory``; empty when unknown."""
    return "" if memory is None else f"{memory / GIB:.1f} GiB of memory"
