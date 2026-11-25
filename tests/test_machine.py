"""The machine line a trigger's {checks} tells: how many CPUs and how much memory there is, after
a blank line when any of it is known."""

import pytest

from orbit.agent.domain.machine import Bytes, Machine, append_machine_line, describe_machine

ADVICE = "Set each build and test step's parallelism to fit it."


@pytest.mark.parametrize(
    ("machine", "line"),
    [
        (
            Machine(cpus=4, memory=Bytes(8_160_000_000)),
            f"This machine: 4 CPUs and 7.6 GiB of memory. {ADVICE}",
        ),
        (Machine(cpus=4), f"This machine: 4 CPUs. {ADVICE}"),
        (Machine(cpus=1), f"This machine: 1 CPU. {ADVICE}"),
        (Machine(memory=Bytes(8 * 2**30)), f"This machine: 8.0 GiB of memory. {ADVICE}"),
        (Machine(), ""),
    ],
)
def test_the_machine_line_names_what_is_known(machine: Machine, line: str) -> None:
    assert describe_machine(machine) == line


def test_the_machine_line_follows_the_text_after_a_blank_line_when_anything_is_known() -> None:
    assert append_machine_line("Steps.", Machine(cpus=2)) == (
        f"Steps.\n\nThis machine: 2 CPUs. {ADVICE}"
    )


def test_the_text_stands_alone_when_nothing_of_the_machine_is_known() -> None:
    assert append_machine_line("Steps.", Machine()) == "Steps."
