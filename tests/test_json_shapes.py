import pytest

from orbit.agent.domain.json_shapes import (
    MAX_DEPTH,
    MAX_ITEMS,
    MAX_KEY_CHARACTERS,
    MAX_KEYS,
    MAX_SHAPE_CHARACTERS,
    describe_json_shape,
)


def nest(depth: int) -> object:
    return "leaf" if depth == 0 else {"a": nest(depth - 1)}


def nest_lists(depth: int) -> object:
    return 1 if depth == 0 else [nest_lists(depth - 1)]


@pytest.mark.parametrize(
    ("value", "shape"),
    [
        ("secret", "string"),
        (3, "number"),
        (2.5, "number"),
        (True, "boolean"),
        (None, "null"),
        ({}, "{}"),
        ([], "[]"),
        (
            {"method": "session/update", "params": {"update": {"rawOutput": "x", "status": "y"}}},
            '{"method": string, "params": {"update": {"rawOutput": string, "status": string}}}',
        ),
        ([1, 2.0, "a", 3, "b"], "[number, string]"),
        ([{"a": 1}, {"a": 2}, {"b": None}], '[{"a": number}, {"b": null}]'),
        ([[True], [False, None]], "[[boolean], [boolean, null]]"),
        ({"ü": 1}, '{"ü": number}'),
        ({'say "hi"\\\n': 1}, '{"say \\"hi\\"\\\\\\u000a": number}'),
        ((1, 2), "tuple"),
    ],
)
def test_a_json_value_is_described_by_its_keys_and_value_types(value: object, shape: str) -> None:
    assert describe_json_shape(value) == shape


def test_containers_past_the_depth_cap_are_described_without_their_contents() -> None:
    deepest_object = '{"a": ' * MAX_DEPTH + "{…}" + "}" * MAX_DEPTH
    deepest_list = "[" * MAX_DEPTH + "[…]" + "]" * MAX_DEPTH
    assert describe_json_shape(nest(MAX_DEPTH + 3)) == deepest_object
    assert describe_json_shape(nest_lists(MAX_DEPTH + 3)) == deepest_list


def test_empty_containers_at_the_depth_cap_stay_empty() -> None:
    assert describe_json_shape(nest(MAX_DEPTH)).count("string") == 1
    assert describe_json_shape({"a": {"b": {"c": {"d": {"e": {}}}}}}).endswith("{}}}}}}")


def test_an_object_shows_at_most_its_first_keys_then_an_ellipsis() -> None:
    value = {f"k{index}": index for index in range(MAX_KEYS + 5)}
    shape = describe_json_shape(value)
    assert shape.count("number") == MAX_KEYS
    assert shape.endswith(f'"k{MAX_KEYS - 1}": number, …}}')


def test_a_list_shows_the_shapes_of_at_most_its_first_items_then_an_ellipsis() -> None:
    value = [{f"k{index}": index} for index in range(MAX_ITEMS + 5)]
    shape = describe_json_shape(value)
    assert shape.count("number") == MAX_ITEMS
    assert shape.endswith(f'{{"k{MAX_ITEMS - 1}": number}}, …]')


def test_a_long_key_is_cut_to_the_limit_ellipsis_included() -> None:
    key = "k" * (MAX_KEY_CHARACTERS + 1)
    assert describe_json_shape({key: 1}) == f'{{"{"k" * (MAX_KEY_CHARACTERS - 1)}…": number}}'


def test_a_key_of_exactly_the_limit_is_kept_whole() -> None:
    key = "k" * MAX_KEY_CHARACTERS
    assert describe_json_shape({key: 1}) == f'{{"{key}": number}}'


def test_a_huge_value_gives_a_description_cut_to_the_limit_ellipsis_included() -> None:
    wide = {f"{index:0{MAX_KEY_CHARACTERS}}": nest(MAX_DEPTH) for index in range(MAX_KEYS)}
    shape = describe_json_shape([wide, [wide], {"b": wide}] * 3)
    assert len(shape) == MAX_SHAPE_CHARACTERS
    assert shape.endswith("…")
