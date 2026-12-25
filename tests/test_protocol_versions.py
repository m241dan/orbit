import pytest

from orbit.protocol.names import SUPPORTED_PROTOCOL_VERSIONS, list_supported_versions


@pytest.mark.parametrize(
    ("current", "supported"),
    [(7, (7,)), (8, (7, 8)), (9, (8, 9))],
)
def test_a_server_speaks_its_version_and_the_one_before_never_older_than_seven(
    current: int, supported: tuple[int, ...]
) -> None:
    assert list_supported_versions(current) == supported


def test_this_orbit_speaks_only_version_seven() -> None:
    assert SUPPORTED_PROTOCOL_VERSIONS == (7,)
