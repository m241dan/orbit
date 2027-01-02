from collections.abc import Mapping

from orbit.tracing.redaction import redact_bare_bearer, redact_text
from orbit.wording import ELLIPSIS, keep_head, strip_controls

KIRO_MCP_UNREACHABLE = "Kiro couldn't connect to orbit's MCP server at"

LONGEST_MCP_ERROR = 300

AGENT_TOKEN_KIND = "agent-token"


def clean_agent_error(error: str, secrets: Mapping[str, str], longest: int) -> str:
    """``error``, untrusted, cleaned of ``secrets``, each mapped to its kind, bearer tokens and
    known secrets, made one line and cut to ``longest`` characters."""
    redacted = redact_bare_bearer(redact_text(error, secrets))
    return keep_head(strip_controls(redacted).strip(), longest, ELLIPSIS)


def word_mcp_unreachable(url: str, reason: str | None, token: str) -> str:
    """The error of a Kiro turn that couldn't reach orbit's MCP server at ``url``, with Kiro's
    untrusted ``reason`` cleaned of the agent's ``token``, bearer tokens and known secrets, made
    one line and cut to :data:`LONGEST_MCP_ERROR` characters."""
    cleaned = clean_agent_error(reason or "", {token: AGENT_TOKEN_KIND}, LONGEST_MCP_ERROR)
    return (
        f"{KIRO_MCP_UNREACHABLE} {url}: {cleaned}" if cleaned else f"{KIRO_MCP_UNREACHABLE} {url}"
    )
