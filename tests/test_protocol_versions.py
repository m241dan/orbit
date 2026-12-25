import pytest

from orbit.protocol.names import (
    SUPPORTED_PROTOCOL_VERSIONS,
    list_supported_versions,
    word_unsupported_version,
)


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


@pytest.mark.parametrize(
    ("version", "supported", "message"),
    [
        (6, (7,), "Protocol version 6 isn't supported; this orbit speaks version 7."),
        (9, (7, 8), "Protocol version 9 isn't supported; this orbit speaks versions 7 and 8."),
        (1, (7, 8), "Protocol version 1 isn't supported; this orbit speaks versions 7 and 8."),
    ],
)
def test_an_unsupported_version_is_named_with_the_versions_this_orbit_speaks(
    version: int, supported: tuple[int, ...], message: str
) -> None:
    assert word_unsupported_version(version, supported) == message
