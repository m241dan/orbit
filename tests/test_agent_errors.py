import pytest

from orbit.agent.domain.agent_errors import (
    AGENT_TOKEN_KIND,
    LONGEST_MCP_ERROR,
    clean_agent_error,
    word_mcp_unreachable,
)
from orbit.wording import ELLIPSIS

MCP_URL = "http://127.0.0.1:8765/mcp"
AGENT_TOKEN = "tok-0123456789abcdef"
UNREACHABLE = f"Kiro couldn't connect to orbit's MCP server at {MCP_URL}"


def test_an_agents_error_is_cleaned_of_its_secrets_and_made_one_line() -> None:
    error = "refused secret-1 with\nBearer abc"

    cleaned = clean_agent_error(error, {"secret-1": AGENT_TOKEN_KIND}, 100)

    assert cleaned == "refused [redacted:agent-token] with Bearer [redacted:bearer-token]"


def test_an_agents_overlong_error_is_cut_with_the_ellipsis() -> None:
    cleaned = clean_agent_error("x" * 20, {}, 10)

    assert cleaned == "x" * 9 + ELLIPSIS


def test_an_agents_blank_error_cleans_to_nothing() -> None:
    assert clean_agent_error(" \n\t ", {}, 10) == ""


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("fetch failed", f"{UNREACHABLE}: fetch failed"),
        (f"refused {AGENT_TOKEN} here", f"{UNREACHABLE}: refused [redacted:agent-token] here"),
        ("got Bearer abc back", f"{UNREACHABLE}: got Bearer [redacted:bearer-token] back"),
        (
            "Authorization: Bearer abc",
            f"{UNREACHABLE}: Authorization: Bearer [redacted:bearer-token]",
        ),
        ("first\nsecond\r\n", f"{UNREACHABLE}: first second"),
        ("bell\x07 and\ttab", f"{UNREACHABLE}: bell and tab"),
        ("", UNREACHABLE),
        (" \n ", UNREACHABLE),
        (None, UNREACHABLE),
    ],
)
def test_kiros_mcp_error_carries_its_reason_cleaned(reason: str | None, message: str) -> None:
    assert word_mcp_unreachable(MCP_URL, reason, AGENT_TOKEN) == message


def test_an_overlong_mcp_reason_is_cut_to_its_bound() -> None:
    message = word_mcp_unreachable(MCP_URL, "x" * (LONGEST_MCP_ERROR * 2), AGENT_TOKEN)

    reason = message.removeprefix(f"{UNREACHABLE}: ")
    assert len(reason) == LONGEST_MCP_ERROR
    assert reason.endswith(ELLIPSIS)
    assert LONGEST_MCP_ERROR == 300
