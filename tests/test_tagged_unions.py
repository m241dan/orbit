from dataclasses import dataclass
from typing import Annotated, Any

import pytest
from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.merge_holds import AnyHold, FindingHold, Hold
from orbit.agent.domain.repository_state import merge_holds_json, parse_merge_holds
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    JobKind,
    KnowledgeReview,
    OwnReview,
    ReviewJob,
    SetReview,
    SuperReview,
)
from orbit.agent.domain.tagged_unions import TaggedUnion


@dataclass(frozen=True)
class Circle:
    radius: int


@dataclass(frozen=True)
class Square:
    side: int


type Shape = Circle | Square

SHAPES: TypeAdapter[Shape] = TypeAdapter(
    Annotated[Shape, TaggedUnion("shape", {"circle": Circle, "square": Square})]
)

SHAPES_OR_CIRCLE: TypeAdapter[Shape] = TypeAdapter(
    Annotated[Shape, TaggedUnion("shape", {"circle": Circle, "square": Square}, "circle")]
)

JOBS: TypeAdapter[ReviewJob] = TypeAdapter(ReviewJob)


@pytest.mark.parametrize(
    ("shape", "saved"),
    [(Circle(2), {"shape": "circle", "radius": 2}), (Square(3), {"shape": "square", "side": 3})],
)
def test_a_tagged_union_saves_each_variant_with_its_tag_and_reads_it_back(
    shape: Shape, saved: dict[str, Any]
) -> None:
    assert SHAPES.dump_python(shape) == saved
    assert SHAPES.validate_python(saved) == shape


def test_a_tagged_union_reads_an_instance_by_its_type() -> None:
    assert SHAPES.validate_python(Square(3)) == Square(3)


@pytest.mark.parametrize("saved", [{"shape": "triangle", "side": 3}, {"side": 3}, "square"])
def test_a_tagged_union_without_a_default_refuses_an_unknown_or_missing_tag(saved: object) -> None:
    with pytest.raises(ValidationError):
        SHAPES.validate_python(saved)


def test_a_tagged_union_reads_a_tagless_record_as_its_default() -> None:
    assert SHAPES_OR_CIRCLE.validate_python({"radius": 2}) == Circle(2)


@pytest.mark.parametrize(
    ("kind", "saved"),
    [
        (CommitReview(("2",)), '{"type":"commit","reviewed":["2"],"concerns":[]}'),
        (
            BatchReview("b1", ("1",), ("6",)),
            '{"type":"batch","batch":"b1","reviewed":["1"],"missing":["6"],"scope":"full",'
            '"concerns":[]}',
        ),
        (
            BatchReview("b1", scope="verdicts"),
            '{"type":"batch","batch":"b1","reviewed":[],"missing":[],"scope":"verdicts",'
            '"concerns":[]}',
        ),
        (SuperReview(), '{"type":"super"}'),
        (KnowledgeReview(), '{"type":"knowledge"}'),
        (OwnReview("lessons"), '{"type":"own","trigger":"lessons"}'),
        (SetReview("mutation"), '{"type":"set","name":"mutation"}'),
    ],
)
def test_each_job_kind_saves_with_its_type_tag_and_reads_back(kind: JobKind, saved: str) -> None:
    job = ReviewJob(commits=("c1",), round=0, kind=kind)
    written = JOBS.dump_json(job).decode()
    assert written == f'{{"commits":["c1"],"round":0,"kind":{saved}}}'
    assert JOBS.validate_json(written) == job


@pytest.mark.parametrize(
    ("hold", "saved"),
    [
        (
            Hold("stress", "c1", "Stress", "", 1),
            '[{"kind":"set","name":"stress","commit":"c1","step":"Stress","output":"","fixes":1,'
            '"visibility":"shown"}]',
        ),
        (
            FindingHold("bugs", "c2", "Fix it", "9", None),
            '[{"kind":"finding","lens":"bugs","commit":"c2","title":"Fix it","task":"9",'
            '"batch":null,"fixes":1,"proof":"none","findings":[]}]',
        ),
    ],
)
def test_each_hold_kind_saves_with_its_kind_tag_and_reads_back(hold: AnyHold, saved: str) -> None:
    assert merge_holds_json((hold,)) == saved
    assert parse_merge_holds(saved) == (hold,)
