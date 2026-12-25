from collections.abc import Mapping
from dataclasses import dataclass
from functools import reduce
from operator import or_
from typing import Annotated, Any

from pydantic import (
    BeforeValidator,
    Discriminator,
    GetCoreSchemaHandler,
    SerializerFunctionWrapHandler,
    Tag,
    WrapSerializer,
)
from pydantic_core import CoreSchema


@dataclass(frozen=True)
class TaggedUnion:
    """Pydantic metadata saving a union of dataclasses as ``{key: tag, **fields}``, one tag per
    type in ``variants``; a saved record without ``key`` reads as ``default``, and with no
    ``default`` it's refused."""

    key: str
    variants: Mapping[str, type]
    default: str = ""

    def build_union(self) -> Any:
        tagged = (self._tag_variant(tag, variant) for tag, variant in self.variants.items())
        return Annotated[reduce(or_, tagged), Discriminator(self._find_tag)]

    def __get_pydantic_core_schema__(
        self, source: object, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return handler.generate_schema(self.build_union())

    def _tag_variant(self, tag: str, variant: type) -> Any:
        return Annotated[variant, BeforeValidator(self._drop_tag), self._mark_tag(tag), Tag(tag)]

    def _find_tag(self, saved: object) -> str:
        match saved:
            case {self.key: tag}:
                return str(tag)
            case dict():
                return self.default
            case _:
                return self._tags.get(type(saved), self.default)

    def _drop_tag(self, saved: object) -> object:
        match saved:
            case dict():
                return {name: value for name, value in saved.items() if name != self.key}
            case _:
                return saved

    def _mark_tag(self, tag: str) -> WrapSerializer:
        def dump_with_tag(value: object, dump: SerializerFunctionWrapHandler) -> dict[str, Any]:
            return {self.key: tag, **dump(value)}

        return WrapSerializer(dump_with_tag)

    @property
    def _tags(self) -> Mapping[type, str]:
        return {variant: tag for tag, variant in self.variants.items()}
