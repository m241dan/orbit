from orbit.agent.application.ports import ChecksUnreadable
from orbit.agent.domain.checks import CONFIG_PATH, ConfiguredChecks, Setup
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, VerificationStep
from tests.merge_hold_helpers import NO_REVIEW, LandingTree


class ScriptedChecks:
    """Reads a project's checks as scripted: each read takes the next of ``answers``, the checks
    it returns or the failure it raises, noting the root it was asked to read."""

    def __init__(self, *answers: ConfiguredChecks | ChecksUnreadable) -> None:
        self.answers = list(answers)
        self.roots: list[str] = []

    def __call__(self, root: str) -> ConfiguredChecks:
        self.roots.append(root)
        answer = self.answers.pop(0)
        if isinstance(answer, ChecksUnreadable):
            raise answer
        return answer


def configured(
    *steps: VerificationStep,
    sets: tuple[CheckSet, ...] = (),
    setup: Setup | None = None,
    triggers: dict[str, Trigger] | None = None,
    skipped: tuple[str, ...] = (),
) -> ConfiguredChecks:
    return ConfiguredChecks(
        steps, sets, setup, NO_REVIEW if triggers is None else triggers, skipped=skipped
    )


def config_tree(*changing: str) -> LandingTree:
    tree = LandingTree()
    tree.changed = {commit: [CONFIG_PATH] for commit in changing}
    return tree
