import os
import socket


def strip_bind_address(error: OSError) -> OSError:
    match error:
        case socket.gaierror():
            return error
        case OSError(errno=int(code)) if code > 0:
            return OSError(code, os.strerror(code))
        case _:
            return error
