import pytest

from orbit.agent.domain.proofs import ProofKind, find_kind_folder, find_spec_folder


@pytest.mark.parametrize(
    ("tracked", "configured", "folder"),
    [
        ((), None, "spec"),
        (("src/app.py", "specs/a.rb", "tests/spec/b.py"), None, "spec"),
        (("src/app.py", "spec/foo_spec.rb"), None, "orbit-spec"),
        (("spec/orbit.toml", "spec/lint/no_eval.yml"), None, "spec"),
        (("spec/foo_spec.rb",), "checks", "checks"),
        ((), "checks", "checks"),
    ],
)
def test_the_spec_folder_is_spec_unless_another_tool_owns_it_or_one_is_configured(
    tracked: tuple[str, ...], configured: str | None, folder: str
) -> None:
    assert find_spec_folder(frozenset(tracked), configured) == folder


@pytest.mark.parametrize(
    ("kind", "folder"), [("test", "orbit-spec/bug-regression"), ("rule", "orbit-spec/lint")]
)
def test_each_kind_of_proof_has_its_own_folder_in_the_spec_folder(
    kind: ProofKind, folder: str
) -> None:
    assert find_kind_folder("orbit-spec", kind) == folder
