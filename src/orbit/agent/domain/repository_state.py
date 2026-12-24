from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    Discriminator,
    NonNegativeInt,
    SerializerFunctionWrapHandler,
    Tag,
    TypeAdapter,
    ValidationError,
    WrapSerializer,
)

from orbit.agent.domain.merge_holds import AnyHold, FindingHold, Hold
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount

type _HoldKind = Literal["set", "finding"]

_SAMPLED: TypeAdapter[dict[str, int]] = TypeAdapter(dict[str, NonNegativeInt])

_FIRED: TypeAdapter[dict[str, datetime]] = TypeAdapter(dict[str, AwareDatetime])

_REVIEW_COUNT: TypeAdapter[SuperReviewCount] = TypeAdapter(SuperReviewCount)

_KNOWLEDGE: TypeAdapter[KnowledgeCount] = TypeAdapter(KnowledgeCount)


def _find_hold_kind(saved: object) -> str:
    match saved:
        case {"kind": kind}:
            return str(kind)
        case FindingHold():
            return "finding"
        case _:
            return "set"


def _mark_kind(kind: _HoldKind) -> WrapSerializer:
    def dump_with_kind(hold: AnyHold, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {"kind": kind, **dump(hold)}

    return WrapSerializer(dump_with_kind)


_HOLDS: TypeAdapter[tuple[AnyHold, ...]] = TypeAdapter(
    tuple[
        Annotated[
            Annotated[Hold, Tag("set"), _mark_kind("set")]
            | Annotated[FindingHold, Tag("finding"), _mark_kind("finding")],
            Discriminator(_find_hold_kind),
        ],
        ...,
    ]
)


def parse_review_count(text: str) -> SuperReviewCount:
    try:
        return _REVIEW_COUNT.validate_json(text)
    except ValidationError:
        return SuperReviewCount()


def knowledge_json(count: KnowledgeCount) -> str:
    return _KNOWLEDGE.dump_json(count).decode()


def parse_knowledge(text: str) -> KnowledgeCount:
    try:
        return _KNOWLEDGE.validate_json(text)
    except ValidationError:
        return KnowledgeCount()


def merge_holds_json(holds: Sequence[AnyHold]) -> str:
    return _HOLDS.dump_json(tuple(holds)).decode()


def parse_merge_holds(text: str) -> tuple[AnyHold, ...]:
    try:
        return _HOLDS.validate_json(text)
    except ValidationError:
        return ()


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
