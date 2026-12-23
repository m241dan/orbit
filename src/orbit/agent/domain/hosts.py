import ipaddress
import re

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

HIGHEST_PORT = 65535

_HOST_NAME = re.compile(
    r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*"
)


def is_host_name(host: str) -> bool:
    return _HOST_NAME.fullmatch(host) is not None


def is_host_or_address(host: str) -> bool:
    return parse_written_address(host) is not None or is_host_name(host)


def is_host_name_or_ipv4(host: str) -> bool:
    return isinstance(parse_written_address(host), ipaddress.IPv4Address) or is_host_name(host)


def parse_written_address(text: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def parse_address(text: str) -> IPAddress | None:
    address = parse_written_address(text)
    return None if address is None else unwrap_ipv4_mapped(address)


def unwrap_ipv4_mapped(address: IPAddress) -> IPAddress:
    mapped = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
    return mapped or address


def is_port(port: int, lowest: int) -> bool:
    return lowest <= port <= HIGHEST_PORT
