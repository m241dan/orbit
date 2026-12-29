from orbit.agent.external.skill_files import SKILL_DIRECTORY

FUZZ_ROUND = "The fuzz round, `tools/fuzz_round.py`:\n\n"


def read_pruning_bullet() -> str:
    checks = (SKILL_DIRECTORY / "python" / "checks.md").read_text(encoding="utf-8")
    bullets = checks.split(FUZZ_ROUND)[1].split("\n\n")[0].split("\n- ")
    return next(" ".join(bullet.split()) for bullet in bullets if "fresh database" in bullet)


def test_python_fuzz_round_pruning_carries_each_current_tests_fuzz_corpus_over() -> None:
    kept = read_pruning_bullet().split("fresh database")[0]
    assert "corpus" in kept
