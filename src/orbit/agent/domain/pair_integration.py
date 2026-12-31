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

READY_POLL = timedelta(seconds=1)

READY_TRIES = 120

PAIR_JOB_RETRY_DELAYS = (timedelta(seconds=10), timedelta(seconds=30), timedelta(minutes=2))

POD_START = "the pod's start"

LANDING_HALTED = "The session is halted, so nothing lands."

LANDING_HELD = "Merges are held in this workspace, so the paired work waits."

LANDING_GONE = "The paired work is no longer parked here, as its session was switched."

LANDING_REBASING = (
    "The base's habitat recipe changed since the recipe the paired work carries was proven, so"
    " the work stays parked while the forge smith rebases its recipe."
)

LANDING_CONFLICT = (
    "The paired work no longer applies cleanly on the base, so it stays parked under its ref."
)

_PROBE = (
    'if command -v curl >/dev/null 2>&1; then exec curl -fsS -o /dev/null "$1"; fi; '
    'if command -v wget >/dev/null 2>&1; then exec wget -q -O- "$1" >/dev/null; fi; '
    "exec python3 -c "
    '"import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=5)" "$1"'
)


@dataclass(frozen=True)
class IntegrationFailed:
    at: str
    workspace_id: str | None
    output: str


def build_pod_spec(
    run: StepRun, digest: str, mounts: ProofMounts, contract: str, binds: tuple[BindMount, ...]
) -> ContainerSpec:
    contract_bind = BindMount(contract, CONTRACT_TARGET, "read-only")
    spec = build_step_spec(run, digest, mounts, (*binds, contract_bind))
    return replace(spec, network="none")


def build_ready_probe(url: str) -> tuple[str, ...]:
    return ("sh", "-c", _PROBE, "ready", url)


def build_step_command(step: IntegrationStep) -> tuple[str, ...]:
    if not step.env:
        return step.command
    variables = (f"{name}={value}" for name, value in step.env.items())
    return ("env", "--", *variables, *step.command)


def name_step(number: int, step: IntegrationStep) -> str:
    return f"step {number} ({shlex.join(step.command)})"


def name_service(service: IntegrationService) -> str:
    return f"service {shlex.join(service.command)}"


def word_not_ready(service: IntegrationService) -> str:
    seconds = int(READY_POLL.total_seconds() * READY_TRIES)
    return f"It didn't answer {service.ready} within {seconds} seconds."


def word_service_exit(status: int, output: str) -> str:
    return f"It exited with status {status} before it was ready:\n{output}"


def word_integration_fix(failure: IntegrationFailed, workspace_id: str) -> str:
    return (
        f"The integration check failed at {failure.at}{_word_where(failure, workspace_id)}: "
        f"{failure.output}\n\n"
        "Fix your side's part of it; the other side gets the same failure. Ask the other "
        "side with send_to_peer if the fix needs both."
    )


def _word_where(failure: IntegrationFailed, workspace_id: str) -> str:
    if failure.workspace_id is None:
        return ""
    whose = "your side" if failure.workspace_id == workspace_id else "the other side"
    return f", run in {failure.workspace_id} ({whose})"


def word_landing_failed(workspace_id: str, reason: str) -> str:
    return f"The paired work in {workspace_id} didn't land, so the pair works on: {reason}"


def is_mended_by_fix(reason: str) -> bool:
    return reason not in (LANDING_HALTED, LANDING_HELD, LANDING_REBASING)


def word_pair_job_failed(error: str) -> str:
    return f"The pair's integration check or landing failed, so the pair works on: {error}"


def find_pair_job_retry_delay(retries: int) -> timedelta | None:
    return PAIR_JOB_RETRY_DELAYS[retries] if retries < len(PAIR_JOB_RETRY_DELAYS) else None


def word_pair_job_given_up(error: str, tries: int) -> str:
    return (
        f"The pair's integration check or landing failed {tries} times, so the pair works on; "
        f"its check runs again once a side's work parks again: {error}"
    )


def word_pairs_not_reopened(error: str) -> str:
    return f"Couldn't set working again the pairs a restart left integrating: {error}"


def word_landing_fix(reason: str) -> str:
    return (
        f"The paired work didn't land: {reason}\n\n"
        "Fix your side's work so it lands on the base as it is now; the pair's integration "
        "check runs again once it's parked."
    )


def word_parked_work_kept(ref: str) -> str:
    return (
        "The paired work it fixes couldn't be brought back onto the coder's tree; it stays "
        f"parked, kept on {ref}."
    )


def word_rebased_work_kept(ref: str) -> str:
    return (
        "Its parked work couldn't be brought back onto the coder's tree to run again over the"
        f" rebased recipe; it stays parked, kept on {ref}."
    )


def word_side_gone(workspace_id: str) -> str:
    return f"{workspace_id} isn't served with the pair's session open."


def word_no_pod_side(workspace_id: str) -> str:
    return f"{workspace_id} runs no steps in containers from a proven habitat."


def describe_parked_hold(pair_id: str, commit: str) -> MergeHold:
    return MergeHold(set=pair_id, commit=commit, reason=PAIR_INTEGRATION)


def start_integrating(pair: TaskPair, parked: tuple[bool, bool]) -> TaskPair | None:
    return replace(pair, state="integrating") if pair.state == "working" and all(parked) else None


REOPENED_STATES: frozenset[PairState] = frozenset({"integrating", "ready", "landing"})


def reopen_pair(pair: TaskPair) -> TaskPair | None:
    return replace(pair, state="working") if pair.state in REOPENED_STATES else None


_MOVES: dict[PairState, frozenset[PairState]] = {
    "integrating": frozenset({"working", "ready"}),
    "ready": frozenset({"working", "landing"}),
    "landing": frozenset({"working", "integrating", "landed"}),
}


def is_pair_over(pair: TaskPair) -> bool:
    return pair.state in ("landed", "given_up", "escalated")


def move_pair(pair: TaskPair, state: PairState) -> TaskPair | None:
    return replace(pair, state=state) if state in _MOVES.get(pair.state, ()) else None
