from orbit.agent.external.skill_files import SKILL_DIRECTORY

FUZZ_ROUND = "The fuzz round, `tools/fuzz_round.py`:\n\n"


def read_pruning_bullet() -> str:
    checks = (SKILL_DIRECTORY / "python" / "checks.md").read_text(encoding="utf-8")
    bullets = checks.split(FUZZ_ROUND)[1].split("\n\n")[0].split("\n- ")
    return next(" ".join(bullet.split()) for bullet in bullets if "fresh database" in bullet)


def test_python_fuzz_pruning_drops_only_what_gone_or_older_tests_saved() -> None:
    dropped = read_pruning_bullet().split("dropping only")[1]
    assert "tests that are gone" in dropped
    assert "older versions of the tests" in dropped
    assert "corpus" not in dropped.split(", so ")[0]
