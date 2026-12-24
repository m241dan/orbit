import os


def strip_bind_address(error: OSError) -> OSError:
    return OSError(error.errno, os.strerror(error.errno)) if error.errno else error
