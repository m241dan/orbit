import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from orbit.agent.domain.runtimes import Failure
from orbit.protocol import PauseReason, UsageChanged, extract_title
from orbit.tracing.redaction import redact_bare_bearer, redact_text
from orbit.wording import ELLIPSIS, keep_head, strip_controls

_LIMIT_HIT = re.compile(r"\bhit your\b.*\blimit\b|\busage limit reached\b", re.IGNORECASE)

_API_UNAVAILABLE = re.compile(
    r"API Error: (?:500|502|503|504|529)\b|overloaded_error|API Error \(Connection error\.\)"
    r"|Request timed out",
    re.IGNORECASE,
)

_KIRO_UNAVAILABLE = re.compile(
    r"\bdispatch failure\b|\b(?:HTTP|status(?: code)?|code)[ :]{1,3}5\d\d\b|overload",
    re.IGNORECASE,
)

_KIRO_RETRYABLE_ERROR_TYPE = "SERVER_ERROR"

_KIRO_LIMIT = re.compile(r"\b(?:limit(?:s|ed)?|quotas?|credits?)\b", re.IGNORECASE)

KIRO_LIMIT_RETRY = timedelta(hours=1)

KIRO_MCP_UNREACHABLE = "Kiro couldn't connect to orbit's MCP server at"

LONGEST_MCP_ERROR = 300

AGENT_TOKEN_KIND = "agent-token"

_OUTAGE_DELAYS = tuple(timedelta(minutes=minutes) for minutes in (2, 5, 10, 20, 30))

RESUMING_NOTE = "Starting the run again after the usage limit."


def outage_resuming_note(name: str) -> str:
    return f"Starting the run again now {name}'s API may be answering."


def tasks_resuming_note(name: str) -> str:
    return f"Starting {name}'s tasks again."


def outage_note(role: str, name: str) -> str:
    return (
        f"{name}'s API isn't answering, so the {role} couldn't reply; "
        "send your message again later."
    )


WAIT_CANCELLED_NOTE = "The run won't start again by itself."

FIX_ERROR_NOTE = (
    "A fix task ended in error, so the run stopped: the work it fixes stays in the coder's tree "
    "until the fix runs again (ctrl+r)."
)


@dataclass(frozen=True)
class Paused:
    until: datetime
    reason: PauseReason
    runtime: str


@dataclass(frozen=True)
class RuntimeStop:
    runtime: str
    failure: Failure
    name: str


@dataclass(frozen=True)
class LimitWaits:
    retry: timedelta = timedelta(minutes=15)
    grace: timedelta = timedelta(minutes=1)


def limit_hit(message: str) -> bool:
    return _LIMIT_HIT.search(message) is not None


def resume_time(usage: UsageChanged | None, now: datetime, waits: LimitWaits) -> datetime:
    last = _last_reset(usage)
    if last is None or last <= now:
        return now + waits.retry
    return last + waits.grace


def limit_resume_time(
    stop: RuntimeStop, usage: UsageChanged | None, now: datetime, waits: LimitWaits
) -> datetime:
    stated = _stated_reset(stop, now)
    if stated is not None:
        return stated
    retry = stop.failure.retry
    own = waits if retry is None else replace(waits, retry=retry)
    return resume_time(usage if usage and usage.runtime == stop.runtime else None, now, own)


def _stated_reset(stop: RuntimeStop, now: datetime) -> datetime | None:
    resets = stop.failure.resets_at
    return resets if resets is not None and resets > now else None


def _last_reset(usage: UsageChanged | None) -> datetime | None:
    resets = [
        limit.resets_at
        for limit in (usage.limits if usage else ())
        if limit.percent >= 100 and limit.resets_at is not None
    ]
    return max(resets, default=None)


def paused_note(at: datetime, name: str) -> str:
    return (
        f"{name}'s usage limit is reached, so the run stopped. It starts again by "
        f"itself at {word_time(at)}; ctrl+r starts it now and ctrl+s cancels that."
    )


@dataclass(frozen=True)
class Outage:
    runtime: str
    error: str
    level: int = 0


def api_unavailable(message: str) -> bool:
    return _API_UNAVAILABLE.search(message) is not None


def claude_failure(message: str) -> Failure | None:
    if limit_hit(message):
        return Failure("usage_limit")
    if api_unavailable(message):
        return Failure("api_unavailable")
    return None


def kiro_failure(message: str) -> Failure | None:
    if KIRO_MCP_UNREACHABLE in message:
        return None
    if _KIRO_RETRYABLE_ERROR_TYPE in message or _KIRO_UNAVAILABLE.search(message):
        return Failure("api_unavailable")
    if _KIRO_LIMIT.search(message):
        return Failure("usage_limit", retry=KIRO_LIMIT_RETRY)
    return None


def word_mcp_unreachable(url: str, reason: str | None, token: str) -> str:
    """The error of a Kiro turn that couldn't reach orbit's MCP server at ``url``, with Kiro's
    untrusted ``reason`` cleaned of the agent's ``token``, bearer tokens and known secrets, made
    one line and cut to :data:`LONGEST_MCP_ERROR` characters."""
    cleaned = clean_agent_error(reason or "", {token: AGENT_TOKEN_KIND}, LONGEST_MCP_ERROR)
    return (
        f"{KIRO_MCP_UNREACHABLE} {url}: {cleaned}" if cleaned else f"{KIRO_MCP_UNREACHABLE} {url}"
    )


def clean_agent_error(error: str, secrets: Mapping[str, str], longest: int) -> str:
    """``error``, untrusted, cleaned of ``secrets``, each mapped to its kind, bearer tokens and
    known secrets, made one line and cut to ``longest`` characters."""
    redacted = redact_bare_bearer(redact_text(error, secrets))
    return keep_head(strip_controls(redacted).strip(), longest, ELLIPSIS)


def outage_after(last: Outage | None, runtime: str, error: str) -> Outage:
    level = 0 if last is None or last.runtime != runtime else last.level + 1
    return Outage(runtime, error, level)


def clears_outage(stop: RuntimeStop | None) -> bool:
    return stop is None or stop.failure.kind != "api_unavailable"


class Outages:
    def __init__(self) -> None:
        self._outages: dict[str, Outage] = {}

    def of(self, runtime: str) -> Outage | None:
        return self._outages.get(runtime)

    def stopped(self, stop: RuntimeStop, error: str) -> Outage | None:
        runtime = stop.runtime
        if clears_outage(stop):
            self.heard_from(runtime)
            return None
        outage = self._outages[runtime] = outage_after(self.of(runtime), runtime, error)
        return outage

    def passed_over(self, stop: RuntimeStop) -> None:
        if clears_outage(stop):
            self.heard_from(stop.runtime)

    def heard_from(self, runtime: str) -> None:
        self._outages.pop(runtime, None)


def outage_delay(level: int) -> timedelta:
    return _OUTAGE_DELAYS[min(level, len(_OUTAGE_DELAYS) - 1)]


def outage_resume_time(stop: RuntimeStop, outage: Outage, now: datetime) -> datetime:
    stated = _stated_reset(stop, now)
    return stated if stated is not None else now + outage_delay(outage.level)


def choose_resume_time(
    stop: RuntimeStop,
    outage: Outage | None,
    usage: UsageChanged | None,
    now: datetime,
    waits: LimitWaits,
) -> datetime:
    if outage is None:
        return limit_resume_time(stop, usage, now, waits)
    return outage_resume_time(stop, outage, now)


def outage_paused_note(at: datetime, error: str, name: str) -> str:
    return (
        f"{name}'s API isn't answering ({extract_title(error)}), so the run"
        f" stopped. It starts again by itself at {word_time(at)}; ctrl+r starts it now and ctrl+s "
        "cancels that."
    )


def word_time(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%a %d %b %H:%M UTC")
