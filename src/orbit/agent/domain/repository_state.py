from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, NonNegativeInt, TypeAdapter, ValidationError

from orbit.agent.domain.merge_holds import AnyHold, FindingHold, Hold
from orbit.agent.domain.reviews import KnowledgeCount
from orbit.agent.domain.tagged_unions import TaggedUnion

_SAMPLED: TypeAdapter[dict[str, int]] = TypeAdapter(dict[str, NonNegativeInt])

_FIRED: TypeAdapter[dict[str, datetime]] = TypeAdapter(dict[str, AwareDatetime])


_KNOWLEDGE: TypeAdapter[KnowledgeCount] = TypeAdapter(KnowledgeCount)


_HOLD_KIND = TaggedUnion("kind", {"set": Hold, "finding": FindingHold}, default="set")

_HOLDS: TypeAdapter[tuple[AnyHold, ...]] = TypeAdapter(tuple[Annotated[AnyHold, _HOLD_KIND], ...])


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
