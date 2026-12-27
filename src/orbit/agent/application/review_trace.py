from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace

from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.application.task_trace import TaskFailed
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import ProofKind
from orbit.agent.domain.proving import ProofCount
from orbit.agent.domain.reviews import ReviewJob
from orbit.protocol import TaskState
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    Span,
    SpanName,
    Telemetry,
    drop_unknown,
    no_span,
    span_block,
)


@dataclass(frozen=True)
class Proving:
    """A prover's task: the ``lens`` that raised its finding, the finding's ``finding_kind``, and
    the kind of ``proof`` that proved it, none while it isn't proven."""

    lens: str
    finding_kind: str | None
    proof: ProofKind | None = None


@dataclass(frozen=True)
class Queued:
    job: ReviewJob
    batch: str
    cap: int
    cause: Span | None = None
    lens: str | None = None
    proving: Proving | None = None


@dataclass
class ReviewTally:
    made: int = 0
    refused: int = 0
    findings: int | None = None
    outcomes: Mapping[str, int] | None = None
    proving: Proving | None = None
    proofs: Mapping[str, Mapping[ProofCount, int]] | None = None

    def found(self) -> None:
        self.findings = (self.findings or 0) + 1

    def record_proof(self, kind: ProofKind) -> None:
        if self.proving is not None:
            self.proving = replace(self.proving, proof=kind)

    def count(self, *, refused: bool) -> None:
        if refused:
            self.refused += 1
        else:
            self.made += 1


@dataclass(frozen=True)
class ReviewTracing:
    telemetry: Telemetry
    workspace: str
    session: Callable[[], str]

    @contextmanager
    def review(
        self, board: TaskBoard, task_id: str, queued: Queued | None
    ) -> Iterator[ReviewTally]:
        """Review task ``task_id``'s span, current for the block and starting its own trace, linked
        to what ``queued`` it. On leaving the block, the span is given the yielded tally and the
        review's usage as ``board`` has it, and ended."""
        attributes = self._identity(board.get(task_id), queued)
        with no_span():
            span = self.telemetry.start(SpanName.REVIEW, attributes, _links(queued))
        tally = ReviewTally(
            findings=None if queued is None or queued.lens is None else 0,
            proving=None if queued is None else queued.proving,
        )
        with span_block(span):
            escaped = True
            try:
                yield tally
                escaped = False
            finally:
                _ended(span, board.find(task_id), tally, failed=escaped)

    def _identity(self, state: TaskState, queued: Queued | None) -> dict[str, AttributeValue]:
        return {
            AttributeKey.WORKSPACE_ID: self.workspace,
            AttributeKey.SESSION_ID: self.session(),
            AttributeKey.ROLE: state.task.role,
            AttributeKey.TRIGGER: state.origin,
            **drop_unknown({AttributeKey.GEN_AI_REQUEST_MODEL: state.task.settings.model}),
            **({} if queued is None else _describe_queued(queued)),
        }


def _describe_queued(queued: Queued) -> dict[str, AttributeValue]:
    return {
        AttributeKey.REVIEW_COMMITS: len(queued.job.commits),
        AttributeKey.REVIEW_ROUND: queued.job.round,
        AttributeKey.REVIEW_BATCH: queued.batch,
        AttributeKey.REVIEW_CAP: queued.cap,
        **drop_unknown({AttributeKey.LENS: queued.lens}),
    }


def _links(queued: Queued | None) -> tuple[Span, ...]:
    if queued is None or queued.cause is None:
        return ()
    return (queued.cause,)


def _ended(span: Span, state: TaskState | None, tally: ReviewTally, *, failed: bool) -> None:
    span.set_attributes(
        {AttributeKey.REVIEW_SUGGESTIONS: tally.made, AttributeKey.REVIEW_REFUSED: tally.refused}
    )
    span.set_attributes(_finding_attributes(tally))
    span.set_attributes(_describe_prover(tally.proving))
    span.set_attributes(_describe_proof_counts(tally.proofs or {}))
    if state is None:
        return
    span.set_attributes(usage_attributes(state.usage))
    if state.status == "error" and not failed:
        span.error(state.reason, TaskFailed(state.reason))


def _finding_attributes(tally: ReviewTally) -> dict[str, AttributeValue]:
    reported: dict[str, AttributeValue] = (
        {} if tally.findings is None else {AttributeKey.REVIEW_FINDINGS: tally.findings}
    )
    outcomes = tally.outcomes or {}
    return reported | {
        f"{AttributeKey.FINDINGS_PREFIX}{name}": count for name, count in outcomes.items()
    }


def _describe_prover(proving: Proving | None) -> dict[str, AttributeValue]:
    if proving is None:
        return {}
    return {
        AttributeKey.PROOF_LENS: proving.lens,
        AttributeKey.PROOF_ENDING: "unproven" if proving.proof is None else "proven",
        **drop_unknown(
            {
                AttributeKey.PROOF_FINDING_KIND: proving.finding_kind,
                AttributeKey.PROOF_KIND: proving.proof,
            }
        ),
    }


def _describe_proof_counts(
    proofs: Mapping[str, Mapping[ProofCount, int]],
) -> dict[str, AttributeValue]:
    return {
        f"{AttributeKey.PROOFS_PREFIX}{lens}.{name}": count
        for lens, counts in proofs.items()
        for name, count in counts.items()
    }
