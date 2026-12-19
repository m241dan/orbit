"""What a host, an address and a port may be, read alike by the user config, the gateway's rules
and the runner's checks."""

import ipaddress
import re

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
"""An IPv4 or IPv6 address."""

HIGHEST_PORT = 65535
"""The highest port a TCP address may name."""

_HOST_NAME = re.compile(
    r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*"
)
"""A DNS name: dot-separated labels of letters, digits and ``-``, none starting or ending with
``-``."""


def is_host_name(host: str) -> bool:
    """Whether ``host`` is a host name, without a scheme, port or path."""
    return _HOST_NAME.fullmatch(host) is not None


def is_host_or_address(host: str) -> bool:
    """Whether ``host`` is a host name or an IP address."""
    return parse_written_address(host) is not None or is_host_name(host)


def is_host_name_or_ipv4(host: str) -> bool:
    """Whether ``host`` is a host name or an IPv4 address, written as one: IPv6 addresses,
    IPv4-mapped ones included, are not."""
    return isinstance(parse_written_address(host), ipaddress.IPv4Address) or is_host_name(host)


def parse_written_address(text: str) -> IPAddress | None:
    """The address ``text`` names, as written, an IPv4-mapped one kept IPv6; none when it isn't
    an address."""
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def parse_address(text: str) -> IPAddress | None:
    """The address ``text`` names, the IPv4 one it carries if it's IPv4-mapped IPv6; none when
    it isn't an address."""
    address = parse_written_address(text)
    return None if address is None else unwrap_ipv4_mapped(address)


def unwrap_ipv4_mapped(address: IPAddress) -> IPAddress:
    """``address``, or the IPv4 address it carries if it's IPv4-mapped IPv6, as a socket
    listening on ``::`` sees an IPv4 peer."""
    mapped = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
    return mapped or address


def is_port(port: int, lowest: int) -> bool:
    """Whether ``port`` is from ``lowest``, ``0`` for a listen address and ``1`` for one to
    connect to, to :data:`HIGHEST_PORT`."""
    return lowest <= port <= HIGHEST_PORT
