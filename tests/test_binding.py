import errno
import os
import socket

from orbit.execution.binding import strip_bind_address

WRAPPED = "error while attempting to bind on address ('127.0.0.1', 8080): address already in use"


def test_a_bind_error_with_an_errno_keeps_only_the_os_reason() -> None:
    stripped = strip_bind_address(OSError(errno.EADDRINUSE, WRAPPED))
    assert stripped.args == (errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))


def test_a_bind_error_without_an_errno_is_kept_as_it_is() -> None:
    error = OSError("no room")
    assert strip_bind_address(error) is error


def test_a_host_lookup_failure_is_kept_with_the_resolvers_reason() -> None:
    error = socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    assert strip_bind_address(error) is error


def test_an_error_with_a_negative_errno_is_kept_as_it_is() -> None:
    error = OSError(-2, "Name or service not known")
    assert strip_bind_address(error) is error
