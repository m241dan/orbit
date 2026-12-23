from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, assert_never

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    TypeAdapter,
    ValidationError,
)

from orbit.agent.domain.merge_holds import AnyHold, FindingHold, Hold
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount

_SAMPLED: TypeAdapter[dict[str, int]] = TypeAdapter(dict[str, NonNegativeInt])

_FIRED: TypeAdapter[dict[str, datetime]] = TypeAdapter(dict[str, AwareDatetime])


class _ReviewCount(BaseModel):
    model_config = ConfigDict(frozen=True)

    since_super: int = Field(ge=0)
    last_super_commit: str | None = None
    super_reviews: int = Field(default=0, ge=0)
    sampled: dict[str, NonNegativeInt] = {}


class _Knowledge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    commits: dict[str, str] = {}
    reviews: NonNegativeInt = 0
    sampled: dict[str, NonNegativeInt] = {}


class _SavedHold(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["set"] = "set"
    name: str
    commit: str
    step: str
    output: str
    fixes: int = Field(ge=0)


class _SavedFindingHold(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["finding"]
    lens: str
    commit: str
    title: str
    task: str
    batch: str | None
    fixes: int = Field(ge=0)


_HOLDS: TypeAdapter[tuple[_SavedHold | _SavedFindingHold, ...]] = TypeAdapter(
    tuple[_SavedHold | _SavedFindingHold, ...]
)


def parse_review_count(text: str) -> SuperReviewCount:
    try:
        count = _ReviewCount.model_validate_json(text)
    except ValidationError:
        return SuperReviewCount()
    return SuperReviewCount(
        count.since_super, count.last_super_commit, count.super_reviews, count.sampled
    )


def knowledge_json(count: KnowledgeCount) -> str:
    saved = _Knowledge(
        commits=dict(count.commits), reviews=count.reviews, sampled=dict(count.sampled)
    )
    return saved.model_dump_json()


def parse_knowledge(text: str) -> KnowledgeCount:
    try:
        saved = _Knowledge.model_validate_json(text)
    except ValidationError:
        return KnowledgeCount()
    return KnowledgeCount(saved.commits, saved.reviews, saved.sampled)


def merge_holds_json(holds: Sequence[AnyHold]) -> str:
    return _HOLDS.dump_json(tuple(_saved_hold(hold) for hold in holds)).decode()


def _saved_hold(hold: AnyHold) -> _SavedHold | _SavedFindingHold:
    match hold:
        case Hold():
            return _SavedHold(
                name=hold.name,
                commit=hold.commit,
                step=hold.step,
                output=hold.output,
                fixes=hold.fixes,
            )
        case FindingHold():
            return _SavedFindingHold(
                kind="finding",
                lens=hold.lens,
                commit=hold.commit,
                title=hold.title,
                task=hold.task,
                batch=hold.batch,
                fixes=hold.fixes,
            )
        case _:
            assert_never(hold)


def parse_merge_holds(text: str) -> tuple[AnyHold, ...]:
    try:
        saved = _HOLDS.validate_json(text)
    except ValidationError:
        return ()
    return tuple(_kept_hold(each) for each in saved)


def _kept_hold(saved: _SavedHold | _SavedFindingHold) -> AnyHold:
    match saved:
        case _SavedHold():
            return Hold(saved.name, saved.commit, saved.step, saved.output, saved.fixes)
        case _SavedFindingHold():
            return FindingHold(
                saved.lens, saved.commit, saved.title, saved.task, saved.batch, saved.fixes
            )
        case _:
            assert_never(saved)


def sampled_json(sampled: Mapping[str, int]) -> str:
    return _SAMPLED.dump_json(dict(sampled)).decode()


def fired_json(fired: Mapping[str, datetime]) -> str:
    return _FIRED.dump_json(dict(fired)).decode()


def parse_fired(text: str) -> dict[str, datetime]:
    try:
        return _FIRED.validate_json(text)
    except ValidationError:
        return {}


def parse_sampled(text: str) -> dict[str, int]:
    try:
        return _SAMPLED.validate_json(text)
    except ValidationError:
        return {}
