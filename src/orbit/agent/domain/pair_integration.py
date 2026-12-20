"""A pair's integration check and its landing: the hold that parks each side's verified work
until the check passes, how each side's container in the check's pod is made, the commands that
ask whether a service is ready and run a step there, what a failure tells each side, and how the
pair's state moves as the check runs and its sides land."""

import shlex
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Literal

from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun
from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pairs import IntegrationService, IntegrationStep, TaskPair
from orbit.agent.domain.step_images import build_step_spec
from orbit.protocol import PAIR_INTEGRATION, MergeHold, PairState

Rebase = Literal["unmoved", "rebased", "conflict"]
"""What came of moving a paired task's parked work onto the base: the base hadn't moved since it
parked, it was moved onto the base and parked again there, or it conflicted there and stays
parked as it was."""

READY_POLL = timedelta(seconds=1)
"""How long the check waits between asking whether a service is ready."""

READY_TRIES = 120
"""How many times the check asks whether a service is ready before it fails, one
:data:`READY_POLL` apart."""

PAIR_JOB_RETRY_DELAYS = (timedelta(seconds=10), timedelta(seconds=30), timedelta(minutes=2))
"""How long a pair whose check or landing failed, as when git or the store did, waits before its
check runs again, by how many times it ran again since its last park; it runs again no more once
they're spent."""

POD_START = "the pod's start"
"""Where an integration check fails when its pod can't start."""

LANDING_HALTED = "The session is halted, so nothing lands."
"""Why a paired task's work doesn't land while its session is halted."""

LANDING_HELD = "Merges are held in this workspace, so the paired work waits."
"""Why a paired task's work doesn't land while a hold on merges is on."""

LANDING_GONE = "The paired work is no longer parked here, as its session was switched."
"""Why a paired task's work doesn't land when it's parked no more by the time the tree is free,
as when its session was switched meanwhile."""

LANDING_CONFLICT = (
    "The paired work no longer applies cleanly on the base, so it stays parked under its ref."
)
"""Why a paired task's work doesn't land when it conflicts with what landed since it parked."""

_PROBE = (
    'if command -v curl >/dev/null 2>&1; then exec curl -fsS -o /dev/null "$1"; fi; '
    'if command -v wget >/dev/null 2>&1; then exec wget -q -O- "$1" >/dev/null; fi; '
    "exec python3 -c "
    '"import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=5)" "$1"'
)


@dataclass(frozen=True)
class IntegrationFailed:
    """An integration check that failed ``at`` a step or service, run in the workspace
    ``workspace_id``, none when it failed before either ran, printing ``output``."""

    at: str
    workspace_id: str | None
    output: str


def build_pod_spec(
    run: StepRun, digest: str, mounts: ProofMounts, contract: str, binds: tuple[BindMount, ...]
) -> ContainerSpec:
    """The container a side runs in in its pair's integration pod: as a verification step's of
    ``run``'s workspace, from the slice ``digest``, with ``mounts``, then ``binds`` and the
    contract's ``contract`` directory read-only at :data:`CONTRACT_TARGET`, on no network, as
    the pod has none."""
    contract_bind = BindMount(contract, CONTRACT_TARGET, "read-only")
    spec = build_step_spec(run, digest, mounts, (*binds, contract_bind))
    return replace(spec, network="none")


def build_ready_probe(url: str) -> tuple[str, ...]:
    """The command asking ``url`` once, from inside a container, exiting 0 if it answers 2xx:
    through curl, else wget, else Python's urllib, whichever the container has, the URL passed
    as an argument, never as shell text."""
    return ("sh", "-c", _PROBE, "ready", url)


def build_step_command(step: IntegrationStep) -> tuple[str, ...]:
    """``step``'s command, run with its variables set through ``env``, after ``--`` so none is
    read as an option; as it is with none."""
    if not step.env:
        return step.command
    variables = (f"{name}={value}" for name, value in step.env.items())
    return ("env", "--", *variables, *step.command)


def name_step(number: int, step: IntegrationStep) -> str:
    """What the integration check's step ``number``, from 1, ``step``, is called."""
    return f"step {number} ({shlex.join(step.command)})"


def name_service(service: IntegrationService) -> str:
    """What the integration check's ``service`` is called."""
    return f"service {shlex.join(service.command)}"


def word_not_ready(service: IntegrationService) -> str:
    """Why ``service`` failed the check: its ``ready`` URL never answered."""
    seconds = int(READY_POLL.total_seconds() * READY_TRIES)
    return f"It didn't answer {service.ready} within {seconds} seconds."


def word_service_exit(status: int, output: str) -> str:
    """Why a service failed the check: it exited with ``status``, printing ``output``."""
    return f"It exited with status {status} before it was ready:\n{output}"


def word_integration_fix(failure: IntegrationFailed, workspace_id: str) -> str:
    """The prompt of the fix the side in the workspace ``workspace_id`` gets for ``failure``:
    where it failed, in which workspace and whose side that is, and its output."""
    return (
        f"The integration check failed at {failure.at}{_word_where(failure, workspace_id)}: "
        f"{failure.output}\n\n"
        "Fix your side's part of it; the other side gets the same failure. Ask the other "
        "side with send_to_peer if the fix needs both."
    )


def _word_where(failure: IntegrationFailed, workspace_id: str) -> str:
    """Where ``failure`` ran, told to the side in ``workspace_id``: in which workspace, and
    whether that's its own side or the other; nothing when it failed before any ran."""
    if failure.workspace_id is None:
        return ""
    whose = "your side" if failure.workspace_id == workspace_id else "the other side"
    return f", run in {failure.workspace_id} ({whose})"


def word_landing_failed(workspace_id: str, reason: str) -> str:
    """The notice saying the pair's side in ``workspace_id`` didn't land, for ``reason``, so
    the pair works on."""
    return f"The paired work in {workspace_id} didn't land, so the pair works on: {reason}"


def is_mended_by_fix(reason: str) -> bool:
    """Whether a paired side whose work didn't land for ``reason`` needs a fix to land: not
    for a halt or a hold on merges, as lifting them tries the landing again."""
    return reason not in (LANDING_HALTED, LANDING_HELD)


def word_pair_job_failed(error: str) -> str:
    """The notice saying the pair's integration check or landing failed for ``error``, such as
    git's or the store's, so the pair works on."""
    return f"The pair's integration check or landing failed, so the pair works on: {error}"


def find_pair_job_retry_delay(retries: int) -> timedelta | None:
    """How long a pair whose check or landing failed waits before its check runs again, having
    run again ``retries`` times since its last park; none once :data:`PAIR_JOB_RETRY_DELAYS`
    are spent."""
    return PAIR_JOB_RETRY_DELAYS[retries] if retries < len(PAIR_JOB_RETRY_DELAYS) else None


def word_pair_job_given_up(error: str, tries: int) -> str:
    """The notice saying the pair's integration check or landing failed for ``error`` for the
    last of its ``tries``, so the pair works on and its check runs again only once a side's work
    parks again."""
    return (
        f"The pair's integration check or landing failed {tries} times, so the pair works on; "
        f"its check runs again once a side's work parks again: {error}"
    )


def word_pairs_not_reopened(error: str) -> str:
    """Why the pairs a restart left integrating, ready or landing weren't all set working
    again: the store failed with ``error``."""
    return f"Couldn't set working again the pairs a restart left integrating: {error}"


def word_landing_fix(reason: str) -> str:
    """The prompt of the fix a paired side gets when its work, parked again, didn't land for
    ``reason``, such as a conflict on the base or a recheck that failed there."""
    return (
        f"The paired work didn't land: {reason}\n\n"
        "Fix your side's work so it lands on the base as it is now; the pair's integration "
        "check runs again once it's parked."
    )


def word_parked_work_kept(ref: str) -> str:
    """Why a fix of a paired side gives up before its agent starts when the side's parked work
    couldn't be brought back onto the coder's tree: it stays parked, kept on ``ref``."""
    return (
        "The paired work it fixes couldn't be brought back onto the coder's tree; it stays "
        f"parked, kept on {ref}."
    )


def word_side_gone(workspace_id: str) -> str:
    """Why a pair's side in ``workspace_id`` takes no part: the workspace isn't served with the
    pair's session open, or runs no work lane."""
    return f"{workspace_id} isn't served with the pair's session open."


def word_no_pod_side(workspace_id: str) -> str:
    """Why the side in ``workspace_id`` takes no place in an integration pod: its steps don't
    run in containers, or its habitat isn't proven."""
    return f"{workspace_id} runs no steps in containers from a proven habitat."


def describe_parked_hold(pair_id: str, commit: str) -> MergeHold:
    """The hold of a paired task's work parked at ``commit`` until the pair ``pair_id``'s
    integration check passes, as frontends see a hold on merges: the pair as its set."""
    return MergeHold(set=pair_id, commit=commit, reason=PAIR_INTEGRATION)


def start_integrating(pair: TaskPair, parked: tuple[bool, bool]) -> TaskPair | None:
    """``pair`` integrating, as both its sides' work is ``parked``, provider's first; none
    unless it works and both are."""
    return replace(pair, state="integrating") if pair.state == "working" and all(parked) else None


REOPENED_STATES: frozenset[PairState] = frozenset({"integrating", "ready", "landing"})
"""The states a restart leaves a pair stuck in, which nothing moves it out of once its check
and landing no longer run, so :func:`reopen_pair` has it work again."""


def reopen_pair(pair: TaskPair) -> TaskPair | None:
    """``pair`` working again, as a restart left it in one of :data:`REOPENED_STATES`; none in
    any other state."""
    return replace(pair, state="working") if pair.state in REOPENED_STATES else None


_MOVES: dict[PairState, frozenset[PairState]] = {
    "integrating": frozenset({"working", "ready"}),
    "ready": frozenset({"working", "landing"}),
    "landing": frozenset({"working", "integrating", "landed"}),
}
"""The states a pair's check and landing may move it to, by the state it's in: none out of any
other, such as ``escalated`` or ``landed``, as nothing the check and landing do moves it there."""


def is_pair_over(pair: TaskPair) -> bool:
    """Whether ``pair`` is landed, given up or escalated, so nothing moves it on again."""
    return pair.state in ("landed", "given_up", "escalated")


def move_pair(pair: TaskPair, state: PairState) -> TaskPair | None:
    """``pair`` in ``state``, as its integration check and landing go on; none if its check and
    landing may not move it there from the state it's in, as once it's escalated meanwhile."""
    return replace(pair, state=state) if state in _MOVES.get(pair.state, ()) else None
