"""The runner's ``registries.conf.d`` drop-in, rendered from ``[images]``, and ``[images]``'
validation."""

import tomllib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import (
    ImageSettings,
    NetworkMode,
    is_registry_name,
    load_images,
)
from orbit.agent.domain.registries_conf import (
    DROP_IN_HEADER,
    WELL_KNOWN_REGISTRIES,
    RegistryPlan,
    build_registry_plan,
    check_registry_plan,
    render_registries_conf,
    render_registry_plan,
)
from tests.registry_keys import ALLOWED_KEYS, find_drop_in_keys

DOCKER_MIRROR = ImageSettings(mirrors={"docker.io": ("mirror.example.com/docker", "m2:5000")})


@pytest.mark.parametrize("mode", ["open", "allow-list"])
def test_without_images_outside_mirrors_only_the_drop_in_is_its_header_alone(
    mode: NetworkMode,
) -> None:
    rendered = render_registries_conf(ImageSettings(), mode)

    assert rendered == DROP_IN_HEADER + "\n"
    assert "registry" not in tomllib.loads(rendered)


def test_a_docker_io_mirror_renders_as_a_registry_with_its_mirrors_in_order() -> None:
    rendered = render_registries_conf(DOCKER_MIRROR, "allow-list")

    assert rendered == (
        f"{DROP_IN_HEADER}\n"
        "\n"
        "[[registry]]\n"
        'location = "docker.io"\n'
        "\n"
        "[[registry.mirror]]\n"
        'location = "mirror.example.com/docker"\n'
        "\n"
        "[[registry.mirror]]\n"
        'location = "m2:5000"\n'
    )
    assert tomllib.loads(rendered)["registry"] == [
        {
            "location": "docker.io",
            "mirror": [{"location": "mirror.example.com/docker"}, {"location": "m2:5000"}],
        }
    ]


def test_mirrors_only_blocks_every_well_known_registry_not_named() -> None:
    images = ImageSettings(
        chainguard=("cgr.dev/chainguard",),
        mirrors={"docker.io": ("quay.io/mirror",)},
    )

    registries = tomllib.loads(render_registries_conf(images, "mirrors-only"))["registry"]

    assert registries == [
        {"location": "docker.io", "mirror": [{"location": "quay.io/mirror"}]},
        *(
            {"location": registry, "blocked": True}
            for registry in WELL_KNOWN_REGISTRIES
            if registry not in {"docker.io", "quay.io", "cgr.dev"}
        ),
    ]


def test_mirrors_only_with_no_names_blocks_every_well_known_registry() -> None:
    images = ImageSettings(chainguard=())

    registries = tomllib.loads(render_registries_conf(images, "mirrors-only"))["registry"]

    assert registries == [
        {"location": registry, "blocked": True} for registry in WELL_KNOWN_REGISTRIES
    ]


def test_the_plan_outside_mirrors_only_holds_the_mirrors_and_blocks_nothing() -> None:
    assert build_registry_plan(DOCKER_MIRROR, "open") == RegistryPlan(
        {"docker.io": ("mirror.example.com/docker", "m2:5000")}
    )


def test_the_plan_in_mirrors_only_blocks_the_well_known_registries_not_named() -> None:
    plan = build_registry_plan(DOCKER_MIRROR, "mirrors-only")

    assert plan.blocked == tuple(
        registry for registry in WELL_KNOWN_REGISTRIES if registry not in {"docker.io", "cgr.dev"}
    )


@pytest.mark.parametrize("mode", ["open", "allow-list", "mirrors-only"])
def test_images_render_as_the_plan_they_make_renders(mode: NetworkMode) -> None:
    assert render_registries_conf(DOCKER_MIRROR, mode) == render_registry_plan(
        build_registry_plan(DOCKER_MIRROR, mode)
    )


def test_a_plan_of_registries_passes_its_check() -> None:
    plan = RegistryPlan({"docker.io": ("m.example.com:5000/docker",)}, ("quay.io",))

    assert check_registry_plan(plan) == plan


@pytest.mark.parametrize(
    "plan",
    [
        RegistryPlan({"https://docker.io": ("m.example.com",)}),
        RegistryPlan({"docker.io": ("m.example.com", "https://docker.io")}),
        RegistryPlan(blocked=("quay.io", "https://docker.io")),
    ],
)
def test_a_plan_naming_what_isnt_a_registry_fails_its_check_naming_it(plan: RegistryPlan) -> None:
    with pytest.raises(ValueError, match=r"^'https://docker\.io' isn't a registry"):
        check_registry_plan(plan)


_NAMES = st.text(st.characters(codec="ascii"), max_size=12).filter(is_registry_name)


@given(
    mirrors=st.dictionaries(_NAMES, st.lists(_NAMES, max_size=3).map(tuple), max_size=3),
    blocked=st.lists(_NAMES, max_size=3).map(tuple),
)
def test_a_checked_plan_renders_to_locations_mirrors_and_blocked_alone(
    mirrors: dict[str, tuple[str, ...]], blocked: tuple[str, ...]
) -> None:
    plan = check_registry_plan(RegistryPlan(mirrors, blocked))

    rendered = render_registry_plan(plan)

    assert find_drop_in_keys(rendered) <= ALLOWED_KEYS
    assert [registry["location"] for registry in tomllib.loads(rendered).get("registry", [])] == [
        *mirrors,
        *blocked,
    ]


def test_by_default_images_name_chainguards_registry_and_no_mirrors() -> None:
    assert ImageSettings() == ImageSettings(
        chainguard=("cgr.dev/chainguard",), mirrors={}, auth_file=None
    )


@pytest.mark.parametrize(
    "registry",
    ["docker.io", "cgr.dev/chainguard", "localhost:5000", "mirror.example.com:443/a/b_c.d-e"],
)
def test_a_host_with_an_optional_port_and_path_is_a_registry(registry: str) -> None:
    assert is_registry_name(registry)


@pytest.mark.parametrize(
    "registry",
    ["", "https://docker.io", "docker.io:0", "docker.io:70000", "-bad.io", "docker.io/", "a b"],
)
def test_a_scheme_a_bad_port_or_a_bad_host_isnt_a_registry(registry: str) -> None:
    assert not is_registry_name(registry)


def test_images_are_read_from_a_config_ignoring_other_tables() -> None:
    images = load_images(
        {
            "habitats": {"enabled": True},
            "images": {
                "chainguard": ["mirror.example.com/chainguard"],
                "mirrors": {"docker.io": ["mirror.example.com/docker"]},
                "auth_file": "auth.json",
            },
        }
    )

    assert images == ImageSettings(
        chainguard=("mirror.example.com/chainguard",),
        mirrors={"docker.io": ("mirror.example.com/docker",)},
        auth_file="auth.json",
    )


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ({"chainguard": ["https://cgr.dev"]}, "images.chainguard"),
        ({"mirrors": {"https://docker.io": ["m.example.com"]}}, "images.mirrors"),
        ({"mirrors": {"docker.io": ["m.example.com/a b"]}}, "images.mirrors"),
        ({"mirrors": {"docker.io": []}}, "images.mirrors"),
        ({"other": 1}, "images.other"),
    ],
)
def test_an_invalid_images_setting_names_its_key(table: dict[str, object], key: str) -> None:
    with pytest.raises(ConfigError, match=f"^{key}"):
        load_images({"images": table})
