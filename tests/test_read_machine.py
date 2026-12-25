from collections.abc import Callable

from orbit.agent.domain.machine import Bytes, Machine
from orbit.agent.external.machine import read_machine
from orbit.execution import ignore_change

PAGES = {"SC_PHYS_PAGES": 2_000_000, "SC_PAGE_SIZE": 4096}


def affinity_of(count: int) -> Callable[[int], set[int]]:

    def affinity(pid: int) -> set[int]:
        assert pid == 0
        return set(range(count))

    return affinity


def sysconf_of(values: dict[str, int]) -> Callable[[str], int]:
    return values.__getitem__


def failing(_: int) -> set[int]:
    raise OSError("not here")


def uncounted() -> int | None:
    raise OSError("not here")


def refusing(_: str) -> int:
    raise ValueError("unrecognized configuration name")


def refusing_only(name: str) -> Callable[[str], int]:

    def sysconf(asked: str) -> int:
        if asked == name:
            raise ValueError("unrecognized configuration name")
        return PAGES[asked]

    return sysconf


def test_it_reads_the_cpus_the_process_may_use_and_the_physical_memory() -> None:
    machine = read_machine(affinity_of(3), lambda: 16, sysconf_of(PAGES))
    assert machine == Machine(3, Bytes(2_000_000 * 4096))


def test_without_affinity_it_counts_the_cpus() -> None:
    assert read_machine(None, lambda: 8, sysconf_of(PAGES)).cpus == 8


def test_when_affinity_fails_it_counts_the_cpus() -> None:
    assert read_machine(failing, lambda: 8, sysconf_of(PAGES)).cpus == 8


def test_an_unknown_sysconf_name_leaves_the_memory_out() -> None:
    assert read_machine(affinity_of(2), lambda: 2, refusing) == Machine(cpus=2)


def test_a_non_positive_page_count_leaves_the_memory_out() -> None:
    pages = sysconf_of({"SC_PHYS_PAGES": -1, "SC_PAGE_SIZE": -1})
    assert read_machine(affinity_of(2), lambda: 2, pages).memory is None


def test_a_zero_page_size_leaves_the_memory_out() -> None:
    pages = sysconf_of({"SC_PHYS_PAGES": 2_000_000, "SC_PAGE_SIZE": 0})
    assert read_machine(affinity_of(2), lambda: 2, pages).memory is None


def test_an_unknown_page_size_alone_leaves_the_memory_out() -> None:
    sysconf = refusing_only("SC_PAGE_SIZE")
    assert read_machine(affinity_of(2), lambda: 2, sysconf).memory is None


def test_an_unknown_page_count_alone_leaves_the_memory_out() -> None:
    sysconf = refusing_only("SC_PHYS_PAGES")
    assert read_machine(affinity_of(2), lambda: 2, sysconf).memory is None


def test_with_an_empty_affinity_it_counts_the_cpus() -> None:
    assert read_machine(affinity_of(0), lambda: 8, sysconf_of(PAGES)).cpus == 8


def test_with_everything_failing_it_knows_nothing() -> None:
    assert read_machine(failing, ignore_change, refusing) == Machine()


def test_with_nothing_to_call_it_knows_nothing() -> None:
    assert read_machine(None, uncounted, None) == Machine()


def test_it_reads_this_machine() -> None:
    assert isinstance(read_machine(), Machine)
