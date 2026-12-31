import ast
from pathlib import Path

from tests.parameter_counts import MCP_TOOLS, list_offenders

SIX = "def command(\n    {marker}\n    a, b, c, d, e, f,\n) -> None:\n    pass\n"

REASON = "# #lizard forgives(parameter_count): Typer takes each option as a parameter."


def find_offenders(relative: str, source: str) -> tuple[str, ...]:
    return list_offenders(Path(relative), source, ast.parse(source))


def test_a_six_parameter_function_is_reported_with_its_path_line_and_count() -> None:
    source = "import os\n\n\ndef build(a, b, c, d, e, f) -> None:\n    pass\n"
    assert find_offenders("src/m.py", source) == ("src/m.py:4 build (6 parameters)",)


def test_a_five_parameter_function_passes() -> None:
    source = "def build(a, b, c, d, e) -> None:\n    pass\n"
    assert find_offenders("src/m.py", source) == ()


def test_a_method_s_self_or_cls_is_not_counted() -> None:
    source = (
        "class Thing:\n"
        "    def build(self, a, b, c, d, e) -> None:\n"
        "        pass\n"
        "\n"
        "    @classmethod\n"
        "    def make(cls, a, b, c, d, e) -> None:\n"
        "        pass\n"
    )
    assert find_offenders("src/m.py", source) == ()


def test_a_bare_star_is_not_counted() -> None:
    source = "def build(a, b, *, c, d, e) -> None:\n    pass\n"
    assert find_offenders("src/m.py", source) == ()


def test_star_args_kwargs_and_positional_only_parameters_are_counted() -> None:
    source = (
        "def gather(a, b, c, d, *args, **kwargs) -> None:\n"
        "    pass\n"
        "\n"
        "def split(a, b, /, c, *, d, e, f) -> None:\n"
        "    pass\n"
    )
    assert find_offenders("src/m.py", source) == (
        "src/m.py:1 gather (6 parameters)",
        "src/m.py:4 split (6 parameters)",
    )


def test_async_nested_and_conditionally_defined_functions_are_checked() -> None:
    source = (
        "async def outer() -> None:\n"
        "    def inner(self, a, b, c, d, e) -> None:\n"
        "        pass\n"
        "\n"
        "class Thing:\n"
        "    if True:\n"
        "        async def run(self, a, b, c, d, e, f) -> None:\n"
        "            pass\n"
    )
    assert find_offenders("src/m.py", source) == (
        "src/m.py:2 inner (6 parameters)",
        "src/m.py:7 run (6 parameters)",
    )


def test_lambdas_are_not_checked() -> None:
    source = "build = lambda a, b, c, d, e, f: None\n"
    assert find_offenders("src/m.py", source) == ()


def test_a_cli_function_with_the_marker_and_a_reason_passes() -> None:
    source = SIX.format(marker=REASON)
    assert find_offenders("src/orbit/cli/command.py", source) == ()


def test_the_python_m_shim_may_carry_the_marker() -> None:
    source = f"def main(a, b, c, d, e, f) -> None:  {REASON}\n    pass\n"
    assert find_offenders("src/orbit/__main__.py", source) == ()


def test_the_mcp_hosts_tools_may_carry_the_marker() -> None:
    source = SIX.format(marker=REASON)
    assert find_offenders(str(MCP_TOOLS), source) == ()


def test_the_marker_without_a_reason_doesn_t_forgive() -> None:
    source = SIX.format(marker="# #lizard forgives(parameter_count):")
    assert find_offenders("src/orbit/cli/command.py", source) == (
        "src/orbit/cli/command.py:1 command (6 parameters)",
    )


def test_the_marker_outside_the_cli_and_the_shim_doesn_t_forgive() -> None:
    source = SIX.format(marker=REASON)
    assert find_offenders("src/orbit/agent/command.py", source) == (
        "src/orbit/agent/command.py:1 command (6 parameters)",
    )


def test_the_marker_in_the_body_doesn_t_forgive() -> None:
    source = f'def command(a, b, c, d, e, f) -> None:\n    """Run."""\n    {REASON}\n'
    assert find_offenders("src/orbit/cli/command.py", source) == (
        "src/orbit/cli/command.py:1 command (6 parameters)",
    )


def test_the_marker_in_a_string_doesn_t_forgive() -> None:
    source = f'def command(a, b, c, d, e, f="{REASON}"):\n    pass\n'
    assert find_offenders("src/orbit/cli/command.py", source) == (
        "src/orbit/cli/command.py:1 command (6 parameters)",
    )
