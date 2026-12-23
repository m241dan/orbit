from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from orbit.agent.domain.server import CertificateDates, certificate_dates, is_revoked
from orbit.wording import counted

CertificateKind = Literal["CA", "server", "client"]


@dataclass(frozen=True)
class ListedCertificate:
    kind: CertificateKind
    name: str
    not_before: datetime
    not_after: datetime
    fingerprint: str
    names: tuple[str, ...] = ()


def certificate_lines(
    certificates: Sequence[ListedCertificate], revoked: Collection[str], now: datetime
) -> tuple[str, ...]:
    rows = [_row(certificate, revoked, now) for certificate in certificates]
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    return tuple(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


def _row(
    certificate: ListedCertificate, revoked: Collection[str], now: datetime
) -> tuple[str, ...]:
    status = (*_validity(certificate, now), *_revocation(certificate, revoked))
    return (
        certificate.kind,
        _name(certificate),
        f"{_utc_date(certificate.not_after):%Y-%m-%d}",
        ", ".join(status),
        certificate.fingerprint,
    )


def _name(certificate: ListedCertificate) -> str:
    if certificate.kind != "server" or not certificate.names:
        return certificate.name
    return f"{certificate.name} ({', '.join(certificate.names)})"


def _validity(certificate: ListedCertificate, now: datetime) -> tuple[str, ...]:
    match certificate_dates(certificate.not_before, certificate.not_after, now):
        case CertificateDates.EXPIRED:
            return ("expired",)
        case CertificateDates.EXPIRING:
            return (_days_left(certificate.not_after, now), "expires soon")
        case CertificateDates.NOT_YET_VALID:
            return (_days_left(certificate.not_after, now), "not yet valid")
        case _:
            return (_days_left(certificate.not_after, now),)


def _days_left(not_after: datetime, now: datetime) -> str:
    days = (_utc_date(not_after) - _utc_date(now)).days
    return f"{counted(days, 'day')} left"


def _utc_date(moment: datetime) -> date:
    return moment.astimezone(UTC).date()


def _revocation(certificate: ListedCertificate, revoked: Collection[str]) -> tuple[str, ...]:
    if certificate.kind == "client" and is_revoked(certificate.fingerprint, revoked):
        return ("revoked",)
    return ()
