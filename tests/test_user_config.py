import re
from pathlib import Path

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import HabitatSettings, ImageSettings, find_memory_sizes
from orbit.agent.domain.layers import Layer, RoleFields, UserRoles
from orbit.agent.domain.memory import MemorySizes, convert_megabytes
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.user_config import (
    read_habitats,
    read_images,
    read_storage,
    read_user_roles,
)
from orbit.cli.backend import load_user_config

BUILT_IN_ROLES = read_built_in_roles()


def test_without_a_file_the_storage_defaults_apply(tmp_path: Path) -> None:
    assert read_storage(tmp_path / "missing") == StorageSettings()


def test_the_files_storage_is_read(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("[storage]\ntool_output_kb = 1\n\n[server]\nport = 1\n")
    assert read_storage(tmp_path) == StorageSettings(tool_output_kb=1)


def test_an_invalid_setting_names_the_file_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[storage]\ntool_output = 3\n")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: storage.tool_output: "):
        read_storage(tmp_path)


def test_invalid_toml_names_the_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[storage\n")
    with pytest.raises(ConfigError, match=re.escape(str(path))):
        read_storage(tmp_path)


def test_without_a_file_no_role_fields_are_set(tmp_path: Path) -> None:
    roles = read_user_roles(tmp_path / "missing", BUILT_IN_ROLES)
    assert (roles.every, roles.named) == (RoleFields(), {})


def test_the_files_role_fields_are_read_as_its_layers(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[storage]
tool_output_kb = 1

[roles]
model = "haiku"

[roles.coder]
effort = "max"
"""
    )
    assert read_user_roles(tmp_path, BUILT_IN_ROLES) == UserRoles(
        Layer("user", str(path)), RoleFields(model="haiku"), {"coder": RoleFields(effort="max")}
    )


def test_an_invalid_role_field_names_the_file_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[roles]\neffort = "extreme"\n')
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: roles.effort: "):
        read_user_roles(tmp_path, BUILT_IN_ROLES)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[roles]\ndepth = "product"\n', "roles.depth"),
        ('[roles.coder]\ndepth = "product"\n', "roles.coder.depth"),
    ],
)
def test_a_depth_for_any_role_but_the_planner_names_the_file(
    tmp_path: Path, text: str, key: str
) -> None:
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(ConfigError) as raised:
        read_user_roles(tmp_path, BUILT_IN_ROLES)
    assert str(raised.value) == f"{path}: {key}: depth applies only to the planner"


def test_an_invalid_planner_depth_names_the_file_and_the_allowed_values(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[roles.planner]\ndepth = "deep"\n')
    with pytest.raises(
        ConfigError, match=f"^{re.escape(str(path))}: roles.planner.depth: "
    ) as raised:
        read_user_roles(tmp_path, BUILT_IN_ROLES)
    assert "'technical', 'behaviour', 'product', 'auto' or 'autonomous'" in str(raised.value)


def test_the_storage_settings_ignore_the_role_fields(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text('[roles]\nmodel = "haiku"\n')
    assert read_storage(tmp_path) == StorageSettings()


HELPER = """
[roles.helper]
instructions = "roles/helper.md"
lane = "helper"
workspace = "snapshot"
merge = false
verify = false
"""


def test_a_personal_roles_instructions_file_is_read_from_the_config_directory(
    tmp_path: Path,
) -> None:
    (tmp_path / "config.toml").write_text(HELPER)
    (tmp_path / "roles").mkdir()
    (tmp_path / "roles" / "helper.md").write_text("You help.\n", encoding="utf-8")
    helper = read_user_roles(tmp_path, BUILT_IN_ROLES).personal["helper"]
    assert (helper.instructions, helper.lane) == ("You help.", "helper")


def test_a_missing_personal_instructions_file_names_both_files_and_the_role(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    path.write_text(HELPER)
    with pytest.raises(ConfigError) as raised:
        read_user_roles(tmp_path, BUILT_IN_ROLES)
    message = str(raised.value)
    assert message.startswith(f"{path}: roles.helper.instructions: ")
    assert str(tmp_path / "roles" / "helper.md") in message


def test_a_built_in_roles_instructions_in_the_user_config_belong_in_the_project_unread(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[roles.coder]\ninstructions = "missing.md"\n')
    with pytest.raises(ConfigError) as raised:
        read_user_roles(tmp_path, BUILT_IN_ROLES)
    assert str(raised.value).startswith(
        f"{path}: roles.coder.instructions: belongs in the project's .orbit/config.toml"
    )


def test_skills_by_path_in_the_user_config_belong_in_the_project(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[[skills]]\npaths = ["src"]\nuse = ["python"]\n')
    with pytest.raises(ConfigError) as raised:
        read_user_roles(tmp_path, BUILT_IN_ROLES)
    assert str(raised.value) == (
        f"{path}: skills: belongs in the project's .orbit/config.toml; the user config sets only"
        " a role's model, effort and runtime, and the planner's depth"
    )


def test_without_a_file_habitats_are_the_defaults(tmp_path: Path) -> None:
    assert read_habitats(tmp_path / "missing") == HabitatSettings()


def test_the_files_habitats_are_read(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text('[habitats]\nbootstrap_image = "localhost/b:1"\n')
    assert read_habitats(tmp_path).bootstrap_image == "localhost/b:1"


def test_a_file_setting_habitats_enabled_is_refused_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[habitats]\nenabled = true\n")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: habitats.enabled was removed"):
        read_habitats(tmp_path)


def test_an_invalid_habitat_setting_names_the_file_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[habitats]\nfoo = 1\n")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: habitats.foo: "):
        read_habitats(tmp_path)


def test_memory_sizes_are_4096_1024_and_512_mb_without_a_file(tmp_path: Path) -> None:
    assert find_memory_sizes(read_habitats(tmp_path / "missing")) == MemorySizes(
        pod=convert_megabytes(4096), agent=convert_megabytes(1024), reader=convert_megabytes(512)
    )


def test_memory_sizes_are_the_files_when_it_sets_them(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        "[habitats]\nmemory_mb = 3000\nagent_memory_mb = 1500\nreader_memory_mb = 700\n"
    )
    assert find_memory_sizes(read_habitats(tmp_path)) == MemorySizes(
        pod=convert_megabytes(3000), agent=convert_megabytes(1500), reader=convert_megabytes(700)
    )


@pytest.mark.parametrize("key", ["memory_mb", "agent_memory_mb", "reader_memory_mb"])
def test_a_memory_setting_of_0_sets_no_limit_for_its_size_alone(tmp_path: Path, key: str) -> None:
    (tmp_path / "config.toml").write_text(f"[habitats]\n{key} = 0\n")
    sizes = find_memory_sizes(read_habitats(tmp_path))
    unset = {
        "memory_mb": sizes.pod,
        "agent_memory_mb": sizes.agent,
        "reader_memory_mb": sizes.reader,
    }
    assert [key for key, size in unset.items() if size is None] == [key]


@pytest.mark.parametrize("key", ["memory_mb", "agent_memory_mb", "reader_memory_mb"])
def test_a_negative_memory_setting_names_the_key(tmp_path: Path, key: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(f"[habitats]\n{key} = -1\n")
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: habitats.{key}: "):
        read_habitats(tmp_path)


def test_the_backends_user_config_carries_the_files_habitats(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("[habitats]\nmemory_mb = 2048\n")
    user = load_user_config(tmp_path)
    assert user.habitats.memory_mb == 2048
    assert user.storage == StorageSettings()


def test_the_backends_user_config_has_the_default_habitats_without_a_file(tmp_path: Path) -> None:
    assert load_user_config(tmp_path / "missing").habitats == HabitatSettings()


def test_without_a_file_images_are_the_defaults(tmp_path: Path) -> None:
    assert read_images(tmp_path / "missing") == ImageSettings()


def test_an_auth_file_in_images_is_refused_as_an_unknown_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[images]\nauth_file = "auth.json"\n')
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: images.auth_file: "):
        read_images(tmp_path)


def test_an_invalid_image_setting_names_the_file_and_the_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[images]\nchainguard = ["https://cgr.dev"]\n')
    with pytest.raises(ConfigError, match=f"^{re.escape(str(path))}: images.chainguard: "):
        read_images(tmp_path)


def test_the_backends_user_config_carries_the_files_images(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text('[images]\nmirrors = {"docker.io" = ["m.example.com"]}\n')
    assert load_user_config(tmp_path).images.mirrors == {"docker.io": ("m.example.com",)}
