from datetime import timedelta

EXPIRY = timedelta(hours=1)


def expires_at(held: timedelta, alone_since: timedelta | None) -> timedelta | None:
    if alone_since is None:
        return None
    return max(held, alone_since) + EXPIRY
