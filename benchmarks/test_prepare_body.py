import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from orbit.tracing import prepare_body

LIMIT_BYTES = 128 * 1024
SMALL = 512 * 1024
LARGE = 5 * 1024 * 1024
SECRETS = {"otlp-header-value-0123456789": "otlp-header"}
LINE = "def handle(event, context): return {'status': 200, 'body': event['body']}\n"
SECRET_LINE = "token otlp-header-value-0123456789 and key sk-ant-api03-abcdefghijklmnop\n"


def _make_tool_result(size: int) -> str:
    block = LINE * 99 + SECRET_LINE
    return block * (size // len(block) + 1)


@pytest.mark.parametrize("size", [SMALL, LARGE], ids=["512 KB", "5 MB"])
def test_preparing_a_body_with_a_megabytes_long_field(
    benchmark: BenchmarkFixture, size: int
) -> None:
    body = {"tool": "Read", "result": _make_tool_result(size)}
    prepared = benchmark(prepare_body, body, LIMIT_BYTES, SECRETS, "log_field_kb")
    assert isinstance(prepared, dict)
    assert "otlp-header-value-0123456789" not in prepared["result"]
