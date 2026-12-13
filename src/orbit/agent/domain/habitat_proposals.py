"""The habitat builder's proposals: what a ``propose_habitat`` call's arguments must hold, read
into a proposal orbit can build, prove and land, or refused naming the argument at fault."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.checks import check_relative_paths, check_steps
from orbit.agent.domain.config_errors import dotted
from orbit.agent.domain.habitat_settings import check_host_names
from orbit.agent.domain.verification import VerificationStep
from orbit.wording import keep_head

NOTES_LIMIT = 4000
"""The most characters of a proposal's notes orbit keeps; longer notes are cut to this."""

_CUT = "\n[… cut]"


@dataclass(frozen=True)
class HabitatProposal:
    """A habitat the builder proposes: its Dockerfile at ``dockerfile_path``, relative to the
    repository's root, built to its stage ``target`` (none for the last), proven by the
    ``verify`` steps while the repository configures no task checks, reaching the
    ``allowed_hosts`` beyond those configured, and the builder's ``notes`` for the owner."""

    dockerfile_path: str
    target: str | None
    verify: tuple[VerificationStep, ...]
    allowed_hosts: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class ProposalRefused:
    """Why a ``propose_habitat`` call is refused: its ``argument`` at fault, and the ``reason``,
    saying where in it and why."""

    argument: str
    reason: str


class _ProposedStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    command: tuple[str, ...]


class _Proposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dockerfile_path: str
    target: str | None = Field(default=None, min_length=1)
    verify: tuple[_ProposedStep, ...] = ()
    allowed_hosts: tuple[str, ...] = ()
    notes: str = ""

    @field_validator("dockerfile_path")
    @classmethod
    def _check_dockerfile(cls, path: str) -> str:
        return check_relative_paths((path,))[0]

    @field_validator("verify")
    @classmethod
    def _check_verify(cls, steps: tuple[_ProposedStep, ...]) -> tuple[_ProposedStep, ...]:
        check_steps(_make_steps(steps))
        return steps

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return check_host_names(hosts)


def _make_steps(steps: tuple[_ProposedStep, ...]) -> tuple[VerificationStep, ...]:
    """The verification steps ``steps`` propose, each in no set."""
    return tuple(VerificationStep(step.name, step.command) for step in steps)


def read_habitat_proposal(arguments: Mapping[str, Any]) -> HabitatProposal | ProposalRefused:
    """The proposal a ``propose_habitat`` call's ``arguments`` make, its notes cut to
    :data:`NOTES_LIMIT`; or why it's refused, naming the first argument at fault."""
    try:
        proposal = _Proposal.model_validate(dict(arguments))
    except ValidationError as exc:
        return _refuse(exc)
    return HabitatProposal(
        dockerfile_path=proposal.dockerfile_path,
        target=proposal.target,
        verify=_make_steps(proposal.verify),
        allowed_hosts=proposal.allowed_hosts,
        notes=keep_head(proposal.notes.strip(), NOTES_LIMIT, _CUT),
    )


def _refuse(error: ValidationError) -> ProposalRefused:
    """The refusal naming ``error``'s first problem: its argument, where in it, and why."""
    problem = error.errors()[0]
    location = problem["loc"]
    return ProposalRefused(str(location[0]), f"{dotted(location)}: {problem['msg']}")
