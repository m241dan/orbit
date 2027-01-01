import functools
import itertools
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

from orbit.agent.domain.containers import RUNNER_LABEL
from orbit.agent.domain.kiro_forwarder import BUSYBOX
from orbit.agent.domain.server import ServerSettings
from orbit.headless.batch_status import word_batch_detail
from orbit.protocol.batches import (
    BatchSpec,
    BatchState,
    BatchSummary,
    RepoProgress,
    RepoState,
    StageSpec,
)
from tests.claude_login import CLAUDE_RUN

READS = [
    "deploy/**",
    ".orbit/Containerfile",
    ".containerignore",
    "README.md",
    "docs/serving/*.md",
    "docs/telemetry/*.md",
    "docs/development/web-frontend.md",
    "web/package.json",
]
ROOT = Path(__file__).resolve().parent.parent
CONTAINERFILE = (ROOT / "deploy" / "Containerfile").read_text()
HABITAT_CONTAINERFILE = (ROOT / ".orbit" / "Containerfile").read_text()
COMPOSE_SERVICES: dict[str, Any] = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())[
    "services"
]
ORBIT = COMPOSE_SERVICES["orbit"]
RUNNER = COMPOSE_SERVICES["runner"]
DEPLOY_README = (ROOT / "deploy" / "README.md").read_text()
CONTAINERIGNORE = (ROOT / ".containerignore").read_text().splitlines()
SERVING = ROOT / "docs" / "serving"
CONTAINER_DOC = (SERVING / "container.md").read_text()
SMOKE_DOC = (SERVING / "smoke-test.md").read_text()
SMOKE = ROOT / "deploy" / "smoke.sh"
WEB_PACKAGE = json.loads((ROOT / "web" / "package.json").read_text())

SHORT_MOUNT = re.compile(
    r"(?P<source>\$\{[^}]+\}|[^:]+):(?P<target>\$\{[^}]+\}|[^:]+)(?P<read_only>:ro)?"
)
SECRET = re.compile(r"\.env|token|key|\.pem", re.I)
PRIVATE_PYTHON = "/opt/orbit/.venv/bin/python"


@dataclass(frozen=True)
class Stage:
    base: str
    name: str
    body: str


STAGE = re.compile(r"^FROM\s+(?P<base>\S+)(?:\s+AS\s+(?P<name>\S+))?\n", re.M | re.I)


def stages(containerfile: str) -> list[Stage]:
    starts = list(STAGE.finditer(containerfile))
    ends = [start.start() for start in starts[1:]] + [len(containerfile)]
    return [
        Stage(start["base"], start["name"] or "", containerfile[start.end() : end])
        for start, end in zip(starts, ends, strict=True)
    ]


def stage_names(containerfile: str) -> list[str]:
    return [stage.name for stage in stages(containerfile) if stage.name]


def global_argument(containerfile: str, name: str) -> str | None:
    preamble = (
        containerfile[: first.start()] if (first := STAGE.search(containerfile)) else containerfile
    )
    found = re.search(rf"^ARG\s+{name}=(\S+)$", preamble, re.M)
    return found.group(1) if found else None


def puts_on_path(containerfile: str, directory: str) -> bool:
    return bool(
        re.search(rf"^\s*(?:ENV\s+)?PATH[=\s].*{re.escape(directory)}", containerfile, re.M)
    )


def links(instructions: str) -> dict[str, str]:
    found = re.findall(r"\bln\s+-sf?\s+(\S+)\s+(\S+)", instructions)
    return {link: target for target, link in found}


@dataclass(frozen=True)
class Mount:
    type: str
    source: str
    read_only: bool = False


def read_mount(entry: str) -> tuple[str, Mount]:
    found = SHORT_MOUNT.fullmatch(entry)
    assert found, entry
    kind = "bind" if found["source"].startswith((".", "/", "~", "${")) else "volume"
    return found["target"], Mount(kind, found["source"], found["read_only"] is not None)


def mounts(service: Mapping[str, Any]) -> dict[str, Mount]:
    return dict(map(read_mount, service["volumes"]))


def environment_value(body: str, name: str) -> str | None:
    found = re.search(rf"^\s*(?:ENV\s+)?{name}=(\S+?)(?:\s+\\)?$", body, re.M)
    return found.group(1) if found else None


def final_environment(name: str) -> str:
    value = environment_value(stages(CONTAINERFILE)[-1].body, name)
    assert value is not None, f"the final stage doesn't set {name}"
    return value


def copies_secret(line: str) -> bool:
    return bool(re.match(r"(COPY|ADD)\s", line) and SECRET.search(line))


def secret_lines(containerfile: str) -> list[str]:
    lines = [line.strip() for line in containerfile.splitlines()]
    return [line for line in lines if copies_secret(line) or "ANTHROPIC_API_KEY" in line]


def test_the_image_exposes_orbits_default_port() -> None:
    assert f"EXPOSE {ServerSettings().port}" in CONTAINERFILE


def test_orbits_healthcheck_asks_readyz_with_its_own_python_isolated_in_one_shell_command() -> None:
    [kind, command] = ORBIT["healthcheck"]["test"]
    assert kind == "CMD-SHELL"
    assert shlex.split(command)[:3] == [PRIVATE_PYTHON, "-I", "-c"]
    assert f"https://127.0.0.1:{ServerSettings().port}/readyz" in command


PROJECTS = "${ORBIT_PROJECTS:?set ORBIT_PROJECTS in deploy/.env to your projects folder}"
STATE = "/home/orbit/.local/state/orbit"
SHARED_VOLUMES = {
    f"{STATE}/checkouts": Mount("volume", "orbit-checkouts"),
    f"{STATE}/homes": Mount("volume", "orbit-homes"),
    f"{STATE}/mirrors": Mount("volume", "orbit-mirrors"),
    f"{STATE}/contracts": Mount("volume", "orbit-contracts"),
}
SOCKET = {"/run/orbit": Mount("volume", "runner-sock")}


def test_orbit_mounts_the_projects_at_their_own_path_its_directories_and_the_runners_alone() -> (
    None
):
    home = final_environment("HOME")
    assert mounts(ORBIT) == SHARED_VOLUMES | SOCKET | {
        "${ORBIT_PROJECTS}": Mount("bind", PROJECTS),
        final_environment("ORBIT_CONFIG_DIR"): Mount("bind", "./orbit-config"),
        final_environment("ORBIT_STATE_DIR"): Mount("volume", "orbit-state"),
        final_environment("CLAUDE_CONFIG_DIR"): Mount("volume", "claude-login"),
        f"{home}/.kiro": Mount("volume", "kiro-home"),
        f"{home}/.local/share/kiro-cli": Mount("volume", "kiro-login"),
        f"{home}/.gitconfig": Mount("bind", "~/.gitconfig", read_only=True),
    }


def test_a_chat_run_in_the_container_starts_in_the_projects_folder_not_orbits_home() -> None:
    assert ORBIT["working_dir"] == "${ORBIT_PROJECTS}"


def test_the_container_runs_as_the_hosts_user() -> None:
    assert ORBIT["user"] == "${UID:-1000}:${GID:-1000}"


def test_compose_builds_orbit_for_the_hosts_user_from_the_chainguard_registry_env_names() -> None:
    assert ORBIT["build"] == {
        "context": "..",
        "dockerfile": "deploy/Containerfile",
        "args": {
            "UID": "${UID:-1000}",
            "GID": "${GID:-1000}",
            "CHAINGUARD_REGISTRY": "${ORBIT_CHAINGUARD_REGISTRY:-cgr.dev/chainguard}",
        },
    }
    assert ORBIT["image"] == "orbit"


def test_the_containerfile_copies_no_credential() -> None:
    assert secret_lines(CONTAINERFILE) == []


@pytest.mark.parametrize(
    "line",
    [
        "COPY deploy/.env /home/orbit/.env",
        "COPY orbit-config/token /home/orbit/.config/orbit/token",
        "ADD server-key.pem /etc/orbit/",
        "ENV ANTHROPIC_API_KEY=sk-ant-secret",
    ],
)
def test_a_copied_credential_is_caught(line: str) -> None:
    assert secret_lines(f"{CONTAINERFILE}{line}\n") == [line]


def test_the_build_context_leaves_out_secrets_logs_and_the_web_apps_packages_and_builds() -> None:
    assert {
        "**/.env",
        "**/grafana.env",
        "**/orbit-config",
        "**/*.pem",
        "**/telemetry-archive",
        ".git",
        "web/node_modules",
        "web/.e2e-dist",
        "web/test-results",
        "src/orbit/web/assets",
    } <= set(CONTAINERIGNORE)


def test_the_build_context_has_one_ignore_file_podmans_own() -> None:
    assert not (ROOT / ".dockerignore").exists()


def test_the_deploy_readme_points_at_the_container_docs() -> None:
    assert "../docs/serving/container.md" in DEPLOY_README
    assert "../docs/serving/smoke-test.md" in DEPLOY_README
    assert "\n# Hosting in a container\n" in CONTAINER_DOC


WOLFI_BASE = "${CHAINGUARD_REGISTRY}/wolfi-base:latest"


def test_the_final_stage_builds_on_wolfi_from_the_chainguard_registry_argument() -> None:
    assert stages(CONTAINERFILE)[-1].base == WOLFI_BASE


def test_the_chainguard_registry_defaults_to_chainguards_own() -> None:
    assert global_argument(CONTAINERFILE, "CHAINGUARD_REGISTRY") == "cgr.dev/chainguard"


def deploy_texts() -> dict[str, str]:
    paths = [
        ROOT / "README.md",
        *SERVING.glob("*.md"),
        *(path for path in (ROOT / "deploy").rglob("*") if path.is_file()),
    ]
    return {
        str(path.relative_to(ROOT)): path.read_text()
        for path in paths
        if path.suffix in {".md", ".sh", ".yaml", ".example", ""} and path.name != "Containerfile"
    }


def test_the_own_base_image_is_gone_from_the_deploy_files_and_docs() -> None:
    texts = {
        **deploy_texts(),
        "deploy/Containerfile": CONTAINERFILE,
        "web-frontend.md": (ROOT / "docs" / "development" / "web-frontend.md").read_text(),
    }
    assert [path for path, text in texts.items() if "BASE_IMAGE" in text] == []
    assert not (SERVING / "own-image.md").exists()


def runs_a_tool_in_orbit(text: str) -> bool:
    return bool(
        re.search(r"\bexec\s+(?:-\S+\s+)*orbit\s+(?:claude|kiro-cli)\b", text)
        or re.search(r"--entrypoint\s+(?:claude|kiro-cli)\s+orbit\b", text)
    )


@pytest.mark.parametrize(
    "line",
    [
        "podman-compose run --rm --no-deps --entrypoint claude orbit auth status",
        "podman-compose run --rm --no-deps --entrypoint kiro-cli orbit login",
        "podman-compose exec orbit claude auth login",
        "podman-compose exec -T orbit kiro-cli whoami",
    ],
)
def test_running_an_agent_cli_in_the_orbit_service_is_caught(line: str) -> None:
    assert runs_a_tool_in_orbit(line)


def test_no_deploy_file_or_serving_doc_runs_an_agent_cli_in_the_orbit_service() -> None:
    assert [path for path, text in deploy_texts().items() if runs_a_tool_in_orbit(text)] == []


TOOLS_IMAGE = "localhost/orbit-tools:latest"
LOGIN_DOCS = {"README.md": (ROOT / "README.md").read_text(), "container.md": CONTAINER_DOC}
SH_BLOCK = re.compile(r"^```sh\n(.*?)^```", re.M | re.S)


def shell_commands(text: str) -> list[list[str]]:
    blocks = SH_BLOCK.findall(text)
    return [
        shlex.split(line, comments=True)
        for block in blocks
        for line in block.replace("\\\n", " ").splitlines()
        if line.strip()
    ]


def tools_runs(text: str, tool: str) -> list[list[str]]:
    return [
        command[2 : command.index(TOOLS_IMAGE) + 1]
        for command in shell_commands(text)
        if command[:2] == ["podman", "run"]
        and TOOLS_IMAGE in command
        and f"/opt/orbit-tools/bin/{tool}" in command
    ]


def without_identity(options: list[str]) -> list[str]:
    return [
        option
        for previous, option in zip(["", *options], options, strict=False)
        if option not in {"--rm", "-it", "--user", "--userns"}
        and previous not in {"--user", "--userns"}
    ]


def volume_targets(options: list[str]) -> dict[str, str]:
    return {
        source.removeprefix("deploy_"): target
        for previous, mount in zip(["", *options], options, strict=False)
        if previous == "-v"
        for source, target in [mount.split(":")[:2]]
    }


SETUP_CLAUDE_OPTIONS = without_identity(shlex.split(CLAUDE_RUN.format(ids="1000:1000")))


@pytest.mark.parametrize("doc", LOGIN_DOCS)
def test_each_docs_claude_login_carries_setups_options(doc: str) -> None:
    runs = tools_runs(LOGIN_DOCS[doc], "claude")
    assert runs
    assert [without_identity(run) for run in runs] == [SETUP_CLAUDE_OPTIONS] * len(runs)


def test_the_container_docs_kiro_login_mounts_its_volumes_where_the_orbit_service_does() -> None:
    runs = tools_runs(CONTAINER_DOC, "kiro-cli")
    targets = {mount.source: target for target, mount in mounts(ORBIT).items()}
    expected = {name: targets[name] for name in ("kiro-login", "kiro-home")}
    assert runs
    assert [volume_targets(run) for run in runs] == [expected] * len(runs)


def test_the_container_doc_no_longer_says_agents_run_in_the_orbit_container() -> None:
    assert "agents run inside the orbit container" not in " ".join(CONTAINER_DOC.lower().split())
    assert "Agents and checks run in habitats, not in the orbit container" in CONTAINER_DOC


def test_the_final_stage_copies_orbit_from_the_bundle_stage() -> None:
    assert "orbit-bundle" in stage_names(CONTAINERFILE)
    final = stages(CONTAINERFILE)[-1].body
    assert re.search(r"^COPY --from=orbit-bundle /opt/orbit /opt/orbit$", final, re.M)


def test_orbits_venv_is_not_on_path() -> None:
    assert not puts_on_path(CONTAINERFILE, "/opt/orbit/.venv/bin")


@pytest.mark.parametrize(
    "line",
    ['ENV PATH="/opt/orbit/.venv/bin:${PATH}"', "ENV PATH /opt/orbit/.venv/bin:/usr/bin"],
)
def test_orbits_venv_put_on_path_is_caught(line: str) -> None:
    assert puts_on_path(f"{CONTAINERFILE}{line}\n", "/opt/orbit/.venv/bin")


ORBIT_LAUNCHER = f'#!/bin/sh\nexec {PRIVATE_PYTHON} -I -m orbit "$@"\n'
LAUNCHER = re.compile(
    r"rm -f (?P<path>\S+) && printf '(?P<script>[^']*)' > (?P=path) && chmod 755 (?P=path)"
)


def launchers(body: str) -> dict[str, str]:
    return {
        found["path"]: found["script"].replace("\\n", "\n")
        for step in instructions(body)
        if step.keyword == "RUN"
        for found in LAUNCHER.finditer(one_line(step.arguments))
    }


def test_only_orbit_goes_on_path_as_a_launcher_running_orbits_python_isolated() -> None:
    final = stages(CONTAINERFILE)[-1].body
    assert launchers(final) == {"/usr/local/bin/orbit": ORBIT_LAUNCHER}
    assert links(final) == {}


INSTRUCTION = re.compile(r"^(?P<keyword>[A-Z]+)\s+(?P<arguments>(?:.*\\\n)*.*)$", re.M)
PACKAGE_MANAGER = re.compile(r"\b(?:apt-get|apt|dnf|yum|apk)\b")


@dataclass(frozen=True)
class Instruction:
    keyword: str
    arguments: str


def instructions(body: str) -> list[Instruction]:
    return [
        Instruction(found["keyword"], found["arguments"]) for found in INSTRUCTION.finditer(body)
    ]


def final_instructions(containerfile: str) -> list[Instruction]:
    return instructions(stages(containerfile)[-1].body)


def final_user(body: str) -> str:
    users = [step.arguments for step in instructions(body) if step.keyword == "USER"]
    return users[-1] if users else ""


def runs_package_manager(body: str) -> bool:
    return any(
        step.keyword == "RUN" and PACKAGE_MANAGER.search(step.arguments)
        for step in instructions(body)
    )


def step_after(steps: list[Instruction], keyword: str, arguments: str) -> Instruction | None:
    found = [
        following
        for step, following in itertools.pairwise(steps)
        if (step.keyword, step.arguments) == (keyword, arguments)
    ]
    return found[0] if found else None


def test_the_final_stage_ends_as_the_build_ids() -> None:
    assert final_user(stages(CONTAINERFILE)[-1].body) == "${UID}:${GID}"


GROUP_FALLBACK = re.compile(
    r'getent group "\$\{GID\}" >/dev/null \|\| groupadd --gid "\$\{GID\}" orbit\b'
)
USER_FALLBACK = re.compile(
    r'getent passwd "\$\{UID\}" >/dev/null \|\| useradd (?P<options>[^;&|]*)'
)
INSTALL_DIRECTORY = re.compile(
    r"\binstall -d (?P<options>(?:-\S+ \S+ )*)(?P<paths>[^-&;|}][^&;|}]*)"
)
BUILD_IDS = {"-o": '"${UID}"', "-g": '"${GID}"'}
PRIVATE_DIRECTORIES = [
    "/home/orbit/.config/orbit",
    "/home/orbit/.local/state/orbit",
    "/home/orbit/.kiro",
    "/home/orbit/.local/share/kiro-cli",
    "/home/orbit/.claude",
]


def one_line(arguments: str) -> str:
    return " ".join(arguments.replace("\\\n", " ").split())


def final_commands(containerfile: str) -> list[str]:
    return [
        one_line(step.arguments)
        for step in final_instructions(containerfile)
        if step.keyword == "RUN"
    ]


def falls_back_to_creating(command: str) -> bool:
    user = USER_FALLBACK.search(command)
    return (
        GROUP_FALLBACK.search(command) is not None
        and user is not None
        and "--home-dir /home/orbit " in user["options"]
    )


def directory_options(command: str) -> dict[str, dict[str, str]]:
    return {
        path: dict(itertools.batched(found["options"].split(), 2, strict=True))
        for found in INSTALL_DIRECTORY.finditer(command)
        for path in found["paths"].split()
    }


def final_directory_options(containerfile: str) -> dict[str, dict[str, str]]:
    return {
        path: options
        for command in final_commands(containerfile)
        for path, options in directory_options(command).items()
    }


def test_the_final_stage_makes_the_group_and_user_only_when_getent_finds_none() -> None:
    assert any(falls_back_to_creating(command) for command in final_commands(CONTAINERFILE))


def test_orbits_home_is_the_build_ids_and_each_volume_directory_private_to_them() -> None:
    options = final_directory_options(CONTAINERFILE)
    assert options["/home/orbit"] == BUILD_IDS
    private = {"-m": "700", **BUILD_IDS}
    assert [path for path in PRIVATE_DIRECTORIES if options[path] != private] == []


def test_git_trusts_no_directory_as_orbits_user_owns_the_projects_it_works_in() -> None:
    assert "safe.directory" not in CONTAINERFILE
    assert "GIT_CONFIG_COUNT" not in CONTAINERFILE
    assert "git config --system" not in CONTAINERFILE


def test_only_the_tools_bootstrap_and_final_stages_run_a_package_manager() -> None:
    using = [stage.name for stage in stages(CONTAINERFILE) if runs_package_manager(stage.body)]
    assert using == ["orbit-tools", "bootstrap", ""]


def test_the_habitat_is_built_apart_from_the_images_orbit_ships_as() -> None:
    assert "toolchain" not in stage_names(CONTAINERFILE)
    assert stage_names(HABITAT_CONTAINERFILE) == ["node", "toolchain"]


def test_the_habitat_and_the_web_apps_build_use_the_same_node() -> None:
    habitat, shipped = (
        named_stage(containerfile, "node").base
        for containerfile in (HABITAT_CONTAINERFILE, CONTAINERFILE)
    )
    assert habitat == shipped


APK_ADD = re.compile(r"^apk add --no-cache (?P<packages>[\w. -]+?) && install -d /usr/local/bin$")
BOOTSTRAP_PACKAGES = {"git", "ca-certificates", "shadow", "posix-libc-utils"}
FINAL_PACKAGES = {"git", "shadow", "posix-libc-utils", "ca-certificates"}


def stage_runs(body: str) -> list[str]:
    return [one_line(step.arguments) for step in instructions(body) if step.keyword == "RUN"]


def apk_packages(body: str) -> set[str] | None:
    runs = [run for run in stage_runs(body) if PACKAGE_MANAGER.search(run)]
    found = APK_ADD.match(runs[0]) if len(runs) == 1 else None
    return set(found["packages"].split()) if found else None


def bootstrap_packages(containerfile: str) -> set[str] | None:
    body = named_stage(containerfile, "bootstrap").body
    return apk_packages(body) if len(stage_runs(body)) == 1 else None


def test_the_bootstrap_stage_is_based_on_wolfi_from_the_chainguard_registry() -> None:
    assert named_stage(CONTAINERFILE, "bootstrap").base == WOLFI_BASE


def test_the_bootstrap_stage_installs_only_git_ca_certificates_and_the_user_tools() -> None:
    assert bootstrap_packages(CONTAINERFILE) == BOOTSTRAP_PACKAGES


def test_the_final_stage_installs_only_git_the_user_tools_and_ca_certificates() -> None:
    assert apk_packages(stages(CONTAINERFILE)[-1].body) == FINAL_PACKAGES


def test_the_containerfile_header_says_how_to_build_the_bootstrap_and_runner_images() -> None:
    header = CONTAINERFILE[: CONTAINERFILE.index("\nFROM ")]
    assert "podman build --target bootstrap -t localhost/orbit-bootstrap:latest deploy" in header
    assert (
        "podman build -f deploy/Containerfile --target orbit-runner"
        " -t localhost/orbit-runner:latest ."
    ) in header


TOOLS_BIN = "/opt/orbit-tools/bin"
TOOLS_INSTALL = re.compile(rf"install -D -m 755 -t {re.escape(TOOLS_BIN)} (?P<files>[^&;|]+)")
KIRO_BINARIES = {"kiro-cli", "kiro-cli-chat", "kiro-cli-term"}
FROM_SOURCE = re.compile(r"\bfrom=(?P<source>[^\s,]+)")
UV_IMAGE = re.compile(
    r"^COPY --from=ghcr\.io/astral-sh/uv:(?P<version>\S+) /uv (?P<target>\S+)$", re.M
)
BUSYBOX_IMAGE = re.compile(
    r"^COPY --from=docker\.io/library/busybox:\d+\.\d+\.\d+-musl@sha256:[0-9a-f]{64}"
    r" /bin/busybox (\S+)$",
    re.M,
)


def tool_install(containerfile: str, marker: str) -> str:
    runs = [
        one_line(step.arguments)
        for step in instructions(named_stage(containerfile, "orbit-tools").body)
        if step.keyword == "RUN"
    ]
    return next((run for run in runs if marker in run), "")


def installed_tools(install: str) -> set[str]:
    found = TOOLS_INSTALL.search(install)
    return (
        {posixpath.basename(path.strip('"')) for path in found["files"].split()} if found else set()
    )


def checks_before_unpacking(install: str) -> bool:
    checked, unpacked = install.find("sha256sum -c"), install.find("zipfile -e")
    return "/stable/index.json" in install and -1 < checked < unpacked


def checks_before_installing(install: str) -> bool:
    checked, installed = install.find("sha256sum -c"), install.find(f"-t {TOOLS_BIN}")
    return "/manifest.json" in install and -1 < checked < installed


def final_sources(containerfile: str) -> set[str]:
    return {
        found["source"]
        for step in final_instructions(containerfile)
        for found in FROM_SOURCE.finditer(step.arguments)
    }


def test_the_tools_stage_pins_claude_and_kiro_as_build_arguments() -> None:
    body = named_stage(CONTAINERFILE, "orbit-tools").body
    assert re.search(r"^ARG CLAUDE_CODE_VERSION=\d+\.\d+\.\d+$", body, re.M)
    assert re.search(r"^ARG KIRO_CLI_VERSION=\d+\.\d+\.\d+$", body, re.M)
    assert "/claude-code-releases/${CLAUDE_CODE_VERSION}" in tool_install(CONTAINERFILE, "claude")
    assert "/stable/${KIRO_CLI_VERSION}/" in tool_install(CONTAINERFILE, "kiro-cli")


def test_the_tools_stage_installs_claude_and_kiros_binaries_in_its_bin_directory() -> None:
    assert installed_tools(tool_install(CONTAINERFILE, "claude-code-releases")) == {"claude"}
    assert installed_tools(tool_install(CONTAINERFILE, "kiro-cli")) == KIRO_BINARIES


def test_the_tools_stage_takes_kiros_static_musl_build_on_both_architectures() -> None:
    install = tool_install(CONTAINERFILE, "kiro-cli")
    assert "package=kirocli-x86_64-linux-musl.zip" in install
    assert "package=kirocli-aarch64-linux-musl.zip" in install


def test_the_tools_stage_copies_the_same_uv_as_the_bundle_into_its_bin_directory() -> None:
    tools = UV_IMAGE.search(named_stage(CONTAINERFILE, "orbit-tools").body)
    bundle = UV_IMAGE.search(bundle_stage(CONTAINERFILE))
    assert tools and bundle
    assert tools["target"] == f"{TOOLS_BIN}/uv"
    assert tools["version"] == bundle["version"]


def test_the_tools_stage_copies_busyboxs_static_build_alone_pinned_by_version_and_digest() -> None:
    copied = BUSYBOX_IMAGE.findall(named_stage(CONTAINERFILE, "orbit-tools").body)
    assert copied == [BUSYBOX]
    assert f"{TOOLS_BIN}/busybox" == BUSYBOX


def test_the_kiro_archive_is_checked_against_kiros_index_before_it_is_unpacked() -> None:
    assert checks_before_unpacking(tool_install(CONTAINERFILE, "kiro-cli"))


def test_claudes_binary_is_checked_against_its_release_manifest_before_it_is_kept() -> None:
    assert checks_before_installing(tool_install(CONTAINERFILE, "claude-code-releases"))


def test_the_toolchain_leaves_the_agent_clis_and_uv_to_the_tools_stage() -> None:
    steps = instructions(named_stage(HABITAT_CONTAINERFILE, "toolchain").body)
    used = " ".join(f"{step.keyword} {step.arguments}" for step in steps)
    assert "claude" not in used
    assert "kiro" not in used
    assert "COPY --from=ghcr.io/astral-sh/uv" not in used


CHROMIUM_DEPS = re.compile(r"\bplaywright@(?P<version>\S+) install-deps chromium\b")


def chromium_deps_versions(body: str) -> list[str]:
    return [
        found["version"]
        for step in instructions(body)
        if step.keyword == "RUN"
        for found in CHROMIUM_DEPS.finditer(step.arguments)
    ]


def test_the_toolchain_installs_chromiums_libraries_from_the_playwright_the_web_app_pins() -> None:
    body = named_stage(HABITAT_CONTAINERFILE, "toolchain").body
    pinned = WEB_PACKAGE["devDependencies"]["@playwright/test"]
    assert chromium_deps_versions(body) == [pinned]


def test_the_toolchain_cleans_apts_lists_and_npms_cache_with_chromiums_libraries() -> None:
    steps = instructions(named_stage(HABITAT_CONTAINERFILE, "toolchain").body)
    found = [step.arguments for step in steps if CHROMIUM_DEPS.search(step.arguments)]
    assert found
    assert "rm -rf /var/lib/apt/lists/* /root/.npm" in found[0]


@pytest.mark.parametrize(
    ("containerfile", "stage"),
    [(HABITAT_CONTAINERFILE, "toolchain"), (CONTAINERFILE, "orbit-tools")],
    ids=["toolchain", "orbit-tools"],
)
def test_a_habitats_stage_has_apt_fetch_over_https_before_its_first_update(
    containerfile: str, stage: str
) -> None:
    runs = stage_runs(named_stage(containerfile, stage).body)
    updating = next(run for run in runs if "apt-get update" in run)
    before, _, _ = updating.partition("apt-get update")
    assert "s|http://deb.debian.org|https://deb.debian.org|g" in before


def test_the_toolchain_keeps_playwrights_browser_in_the_worktree() -> None:
    steps = instructions(named_stage(HABITAT_CONTAINERFILE, "toolchain").body)
    assert "PLAYWRIGHT_BROWSERS_PATH=0" in [
        step.arguments.strip() for step in steps if step.keyword == "ENV"
    ]


def test_the_toolchain_has_npx_and_as_many_test_workers_as_a_checks_memory_holds() -> None:
    body = named_stage(HABITAT_CONTAINERFILE, "toolchain").body
    assert any(run.endswith("npx-cli.js /usr/local/bin/npx") for run in stage_runs(body))
    assert "PYTEST_XDIST_AUTO_NUM_WORKERS=5" in [
        step.arguments.strip() for step in instructions(body) if step.keyword == "ENV"
    ]


def test_the_toolchain_runs_checks_on_the_python_uv_installs() -> None:
    body = named_stage(HABITAT_CONTAINERFILE, "toolchain").body
    settings = [step.arguments.strip() for step in instructions(body) if step.keyword == "ENV"]
    assert "UV_PYTHON_INSTALL_DIR=/opt/python" in settings
    assert "UV_PYTHON_PREFERENCE=only-managed" in settings
    assert any("uv python install 3.14" in run for run in stage_runs(body))


def test_the_toolchain_compiles_its_pythons_library_as_no_check_can_write_there() -> None:
    [install] = [
        run
        for run in stage_runs(named_stage(HABITAT_CONTAINERFILE, "toolchain").body)
        if "uv python install" in run
    ]
    assert "-m compileall -q /opt/python" in install
    assert "os.cpython-314.pyc" in install


def test_the_final_stage_takes_only_orbits_bundle_from_another_stage() -> None:
    assert final_sources(CONTAINERFILE) == {"orbit-bundle"}


def test_the_bases_command_is_cleared_after_the_entrypoint() -> None:
    steps = final_instructions(CONTAINERFILE)
    entrypoint = '["orbit", "serve"]'
    assert step_after(steps, "ENTRYPOINT", entrypoint) == Instruction("CMD", "[]")


@pytest.mark.parametrize(
    "script",
    [
        "smoke.sh",
        "setup.sh",
        "load-images.sh",
        "limit-processes.sh",
        "backup.sh",
        "import-state.sh",
    ],
)
def test_each_script_run_by_hand_is_executable(script: str) -> None:
    assert os.access(ROOT / "deploy" / script, os.X_OK)


def test_the_docs_document_the_smoke_script_and_the_registry_variable() -> None:
    assert "deploy/smoke.sh" in SMOKE_DOC
    assert "ORBIT_CHAINGUARD_REGISTRY" in CONTAINER_DOC
    assert "smoke.sh" in DEPLOY_README


UV_SYNC = re.compile(r"\buv\s+sync\b(?P<options>[^&;|]*)")


def named_stage(containerfile: str, name: str) -> Stage:
    found = [stage for stage in stages(containerfile) if stage.name == name]
    assert found, f"the Containerfile has no stage {name}"
    return found[0]


def bundle_stage(containerfile: str) -> str:
    return named_stage(containerfile, "orbit-bundle").body


def run_commands(body: str) -> list[str]:
    return [
        step.arguments.replace("\\\n", " ") for step in instructions(body) if step.keyword == "RUN"
    ]


def uv_syncs(body: str) -> list[str]:
    return [
        found["options"] for command in run_commands(body) for found in UV_SYNC.finditer(command)
    ]


def is_under_orbit(path: str | None) -> bool:
    return path is not None and posixpath.normpath(path).startswith("/opt/orbit/")


@pytest.mark.parametrize("variable", ["UV_PYTHON_INSTALL_DIR", "UV_PROJECT_ENVIRONMENT"])
def test_the_bundle_keeps_orbits_python_and_venv_under_opt_orbit(variable: str) -> None:
    assert is_under_orbit(environment_value(bundle_stage(CONTAINERFILE), variable))


def test_the_bundle_uses_only_uvs_own_python() -> None:
    assert environment_value(bundle_stage(CONTAINERFILE), "UV_PYTHON_PREFERENCE") == "only-managed"


def test_every_bundle_sync_is_locked_on_python_3_14_without_dev_and_with_telemetrys_extras() -> (
    None
):
    syncs = uv_syncs(bundle_stage(CONTAINERFILE))
    options = {"--frozen", "--no-dev", "--all-extras", "--python", "3.14"}
    assert syncs
    assert all(options <= set(sync.split()) for sync in syncs)


def test_the_bundles_last_sync_installs_orbit_rather_than_linking_the_source() -> None:
    assert "--no-editable" in uv_syncs(bundle_stage(CONTAINERFILE))[-1].split()


UV_PYTHON_INSTALL = re.compile(r"\buv\s+python\s+install\b(?P<versions>[^&;|]*)")
DEPENDENCY_FILES = {"pyproject.toml", "uv.lock"}


def context_sources(step: Instruction) -> list[str]:
    words = step.arguments.split()
    from_elsewhere = any(word.startswith("--from") for word in words)
    return (
        []
        if step.keyword != "COPY" or from_elsewhere
        else [word for word in words[:-1] if not word.startswith("--")]
    )


def steps_before_checkout(body: str) -> list[Instruction]:
    steps = instructions(body)
    found = [index for index, step in enumerate(steps) if context_sources(step) == ["."]]
    assert found, "the stage doesn't copy the whole checkout"
    return steps[: found[0]]


def steps_before_first_copy(body: str) -> list[Instruction]:
    return list(itertools.takewhile(lambda step: not context_sources(step), instructions(body)))


def installs_python(steps: list[Instruction], version: str) -> bool:
    wanted = re.compile(rf"(?:^|\s){re.escape(version)}(?:\s|$)")
    return any(
        wanted.search(found["versions"])
        for step in steps
        if step.keyword == "RUN"
        for found in UV_PYTHON_INSTALL.finditer(step.arguments)
    )


def syncs_without_the_project(steps: list[Instruction]) -> bool:
    return any(
        "--no-install-project" in found["options"].split()
        for step in steps
        if step.keyword == "RUN"
        for found in UV_SYNC.finditer(step.arguments.replace("\\\n", " "))
    )


def copied_from_context(steps: list[Instruction]) -> set[str]:
    return {source for step in steps for source in context_sources(step)}


def test_the_bundle_installs_python_before_copying_from_the_context() -> None:
    assert installs_python(steps_before_first_copy(bundle_stage(CONTAINERFILE)), "3.14")


def test_the_bundle_syncs_the_dependencies_without_orbit_before_copying_the_checkout() -> None:
    assert syncs_without_the_project(steps_before_checkout(bundle_stage(CONTAINERFILE)))


def test_the_bundle_copies_the_checkout_into_the_directory_it_syncs_from() -> None:
    body = bundle_stage(CONTAINERFILE)
    assert "\nWORKDIR /opt/orbit/src\n" in body
    assert "\nCOPY . /opt/orbit/src\n" in body


def test_the_bundle_copies_only_the_dependency_files_before_the_checkout() -> None:
    copied = copied_from_context(steps_before_checkout(bundle_stage(CONTAINERFILE)))
    assert copied == DEPENDENCY_FILES


WEB_ENTRYPOINT = [
    PRIVATE_PYTHON,
    "-I",
    "-m",
    "orbit",
    "web",
    "--listen",
    "0.0.0.0:8433",
    "--assets",
    "/opt/orbit-web/assets",
]


def stage_steps(containerfile: str, name: str, keyword: str) -> list[str]:
    body = named_stage(containerfile, name).body
    return [step.arguments for step in instructions(body) if step.keyword == keyword]


def test_the_web_stages_come_before_the_final_stage_which_stays_the_default_target() -> None:
    names = [stage.name for stage in stages(CONTAINERFILE)]
    assert names[-3:] == ["web-assets", "web", ""]


def test_the_web_assets_install_the_locked_packages_before_copying_the_app() -> None:
    copies = stage_steps(CONTAINERFILE, "web-assets", "COPY")
    runs = stage_steps(CONTAINERFILE, "web-assets", "RUN")
    assert named_stage(CONTAINERFILE, "web-assets").base == "node"
    assert copies[0].split()[:2] == ["web/package.json", "web/package-lock.json"]
    assert runs[0].startswith("npm ci")
    assert [copy.split()[0] for copy in copies[1:]] == ["web", "schema"]
    assert runs[-1] == "ORBIT_WEB_OUT=/opt/orbit-web/assets npm run build"


def test_the_web_assets_skip_playwrights_browser() -> None:
    assert stage_steps(CONTAINERFILE, "web-assets", "ENV") == ["PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1"]


def test_the_web_stage_holds_orbits_bundle_and_the_web_apps_assets() -> None:
    assert named_stage(CONTAINERFILE, "web").base == "debian:bookworm-slim"
    assert stage_steps(CONTAINERFILE, "web", "COPY") == [
        "--from=orbit-bundle /opt/orbit /opt/orbit",
        "--from=web-assets /opt/orbit-web/assets /opt/orbit-web/assets",
    ]


def test_the_web_stage_runs_as_the_build_ids_at_home_in_orbits_home() -> None:
    body = named_stage(CONTAINERFILE, "web").body
    assert final_user(body) == "${UID}:${GID}"
    assert environment_value(body, "HOME") == "/home/orbit"
    assert falls_back_to_creating(one_line(stage_steps(CONTAINERFILE, "web", "RUN")[0]))


def test_the_web_stage_runs_orbit_web_on_every_address_with_the_built_assets() -> None:
    [entrypoint] = stage_steps(CONTAINERFILE, "web", "ENTRYPOINT")
    assert json.loads(entrypoint) == WEB_ENTRYPOINT
    assert stage_steps(CONTAINERFILE, "web", "EXPOSE") == ["8433"]


def test_the_smoke_script_checks_the_stacks_web_app_through_nginx_once_healthy() -> None:
    smoke = SMOKE.read_text()
    assert 'WEB_URL="http://127.0.0.1:$(web_port)"' in smoke
    assert "until healthy orbit && healthy orbit-web; do" in smoke
    assert "-H 'Host: localhost' \"$WEB_URL/healthz\"" in smoke
    assert "*'\"wss://orbit:7433/\"'*) ;;" in smoke


STANDIN_PODMAN = """#!/bin/sh
case "$*" in
    *service=runner*) echo "${STANDIN_RUNNER-Up 2 minutes}" ;;
    *) echo 'Up 1 minute (healthy)' ;;
esac
"""
"""A stand-in podman: each service healthy, and the runner as ``STANDIN_RUNNER`` says."""

STANDIN_COMPOSE = """#!/bin/sh
LABEL=orbit.started-by
LISTING="podman ps --filter label=$LABEL --format {{.ID}} {{index .Labels \\"$LABEL\\"}}"
echo "$(basename "$PWD") $*" >> "$STANDIN_LOGS/compose.log"
case "$*" in
    *"sh -c"*) cat >> "$STANDIN_LOGS/written.log" ;;
    *"habitat build"*) exit "${STANDIN_BUILD:-0}" ;;
    *"batch start"*)
        if [ -n "${STANDIN_HANG:-}" ]; then exec sleep "$STANDIN_HANG"; fi
        exit "${STANDIN_START:-0}" ;;
    *"batch status"*) printf '%s\n' "$STANDIN_STATUS" ;;
    *"batch delete"*) exit "${STANDIN_DELETE:-0}" ;;
    *"$LISTING") printf '%s' "${STANDIN_LEFTOVER:-}" ;;
esac
"""
"""A stand-in podman-compose, logging each call: ``STANDIN_BUILD`` and ``STANDIN_DELETE`` give the
habitat build's and ``orbit batch delete``'s status, ``STANDIN_START`` the batch start's or
``STANDIN_HANG`` its seconds of hanging, ``STANDIN_STATUS`` what ``orbit batch status`` says, and
``STANDIN_LEFTOVER`` the runner's labelled containers."""


def word_smoke_status(state: BatchState, repo_state: RepoState, reason: str, phase: int) -> str:
    stage = StageSpec(title="Smoke test", goal="Add 'smoke test' to docs/log.md.")
    progress = RepoProgress(
        repo="/projects/orbit",
        workspace_id="w1",
        stage=0,
        state=repo_state,
        reason=reason,
        phase=phase,
    )
    spec = BatchSpec(name="smoke-1", repos=("/projects/orbit",), stages=(stage,))
    batch = BatchSummary(name="smoke-1", spec=spec, state=state, repos=(progress,))
    return "\n".join(word_batch_detail(batch))


LANDED_STATUS = word_smoke_status("finished", "done", "", 1)


@dataclass(frozen=True)
class StackRun:
    status: int
    output: str
    errors: str
    curled: list[str]
    composed: list[str]
    written: str


def run_stack(
    tmp_path: Path,
    env_file: str | None,
    environment: dict[str, str],
    tools_added: Mapping[str, str] | None = None,
) -> StackRun:
    """Run the smoke script's stack check with stand-in tools, and ``tools_added``, by name, in
    its ``bin/``, each logging in ``$STANDIN_LOGS``."""
    deploy = tmp_path / "repo" / "deploy"
    deploy.mkdir(parents=True)
    shutil.copy(SMOKE, deploy / "smoke.sh")
    if env_file is not None:
        (deploy / ".env").write_text(env_file)
    tools = tmp_path / "bin"
    tools.mkdir()
    logs = tmp_path / "logs"
    logs.mkdir()
    curl = (
        "#!/bin/sh\nfor arg; do last=$arg; done\n"
        f'echo "$last" >> {shlex.quote(str(logs / "curl.log"))}\n'
        'echo \'{"control_plane": "wss://orbit:7433/"}\'\n'
    )
    stand_ins = {"podman": STANDIN_PODMAN, "podman-compose": STANDIN_COMPOSE, "curl": curl}
    for name, script in {**stand_ins, **(tools_added or {})}.items():
        (tools / name).write_text(script)
        (tools / name).chmod(0o755)
    path = f"{tools}{os.pathsep}{os.environ['PATH']}"
    unset = {"ORBIT_WEB_PORT", "ORBIT_PROJECTS", "SMOKE_REPOSITORY", "SMOKE_TASK_TIMEOUT"}
    clean = {name: value for name, value in os.environ.items() if name not in unset}
    ran = subprocess.run(
        ["bash", str(deploy / "smoke.sh"), "stack"],
        env={
            **clean,
            "PATH": path,
            "STANDIN_LOGS": str(logs),
            "STANDIN_STATUS": LANDED_STATUS,
            **environment,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )

    def read(name: str) -> str:
        return (logs / name).read_text() if (logs / name).exists() else ""

    return StackRun(
        ran.returncode,
        ran.stdout,
        ran.stderr,
        read("curl.log").splitlines(),
        read("compose.log").splitlines(),
        read("written.log"),
    )


SMOKE_PROJECTS = {"ORBIT_PROJECTS": "/projects"}


@pytest.mark.parametrize(
    ("env_file", "environment", "port"),
    [
        ("ORBIT_WEB_PORT=9433\nORBIT_WEB_PORT='9533'\n", {}, 9533),
        ("ORBIT_WEB_PORT=9433\n", {"ORBIT_WEB_PORT": "9633"}, 9633),
        ("# ORBIT_WEB_PORT=9433\n", {}, 8433),
        (None, {}, 8433),
    ],
    ids=["last-line-unquoted", "environment-first", "commented", "no-env-file"],
)
def test_the_smoke_stack_check_asks_the_web_port_the_environment_or_env_sets_else_8433(
    tmp_path: Path, env_file: str | None, environment: dict[str, str], port: int
) -> None:
    ran = run_stack(tmp_path, env_file, {**SMOKE_PROJECTS, **environment})
    assert ran.status == 0, ran.errors
    assert ran.curled == [
        f"http://127.0.0.1:{port}/healthz",
        f"http://127.0.0.1:{port}/config.json",
    ]


@dataclass(frozen=True)
class SmokeRun:
    result: subprocess.CompletedProcess[str]
    calls: list[str]


def run_smoke_image(tmp_path: Path, failing: str | None) -> SmokeRun:
    deploy = tmp_path / "repo" / "deploy"
    deploy.mkdir(parents=True)
    shutil.copy(SMOKE, deploy / "smoke.sh")
    tools = tmp_path / "bin"
    tools.mkdir()
    log = tmp_path / "podman.log"
    (tools / "podman").write_text(
        f'#!/bin/sh\necho "$*" >> {shlex.quote(str(log))}\n'
        f'[ "$1" != {shlex.quote(failing or "")} ]\n'
    )
    (tools / "podman").chmod(0o755)
    result = subprocess.run(
        ["bash", str(deploy / "smoke.sh")],
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return SmokeRun(result, log.read_text().splitlines())


def test_the_smoke_script_builds_the_image_and_runs_orbit_help_in_it(tmp_path: Path) -> None:
    run = run_smoke_image(tmp_path, None)
    assert run.result.returncode == 0
    assert run.calls == [
        "build -f deploy/Containerfile -t orbit-smoke:latest .",
        "run --rm --entrypoint orbit orbit-smoke:latest --help",
        "image rm orbit-smoke:latest",
    ]
    assert run.result.stdout.splitlines()[-1] == "PASS image"


def test_the_smoke_script_fails_and_still_removes_the_image_when_orbit_help_fails(
    tmp_path: Path,
) -> None:
    run = run_smoke_image(tmp_path, "run")
    assert run.result.returncode == 1
    assert run.result.stdout.splitlines()[-1] == "FAIL image"
    assert "orbit --help failed" in run.result.stderr
    assert run.calls[-1] == "image rm orbit-smoke:latest"


def test_the_smoke_script_fails_without_running_or_removing_anything_when_the_build_fails(
    tmp_path: Path,
) -> None:
    run = run_smoke_image(tmp_path, "build")
    assert run.result.returncode == 1
    assert run.result.stdout.splitlines()[-1] == "FAIL image"
    assert "the build failed" in run.result.stderr
    assert [call for call in run.calls if call.startswith(("run ", "image rm "))] == []


def test_the_smoke_script_refuses_an_unknown_mode_with_its_usage(tmp_path: Path) -> None:
    deploy = tmp_path / "repo" / "deploy"
    deploy.mkdir(parents=True)
    shutil.copy(SMOKE, deploy / "smoke.sh")
    result = subprocess.run(
        ["bash", str(deploy / "smoke.sh"), "docker.io/library/ubuntu:24.04"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert "usage: deploy/smoke.sh [stack]" in result.stderr


PODMAN_IMAGE = "quay.io/podman/stable:v5.6"
HABITAT_DEV = (ROOT / "deploy" / "compose.habitat-dev.yaml").read_text()
RUNNER_START = "/usr/local/bin/orbit-runner-start"
ISOLATED_CONF = "/etc/containers/containers.conf.d/90-isolated.conf"
S1_ISOLATION = {
    "containers": {
        "netns": "bridge",
        "userns": "",
        "ipcns": "private",
        "utsns": "private",
        "cgroupns": "private",
        "cgroups": "enabled",
    }
}
CGROUP_MOVE = (
    "for p in $(cat /sys/fs/cgroup/cgroup.procs); "
    'do echo "$p" > /sys/fs/cgroup/init/cgroup.procs 2>/dev/null || true; done'
)
STORAGE_STEP_START = 'store="${ORBIT_RUNNER_STORAGE:-/var/lib/containers/storage}"'
FUSE_SETTINGS = (
    '[storage.options.overlay]\nmount_program = "/usr/bin/fuse-overlayfs"\n'
    'mountopt = "nodev,fsync=0"\n'
)
NATIVE_SETTINGS = '[storage.options.overlay]\nmountopt = "nodev"\n'
NATIVE_MARK = ".orbit-native-overlay"
WRITTEN_FILE = re.compile(r"printf '(?P<text>[^']*)' > (?P<path>/etc/\S+)")


def runner_stage(containerfile: str) -> str:
    return named_stage(containerfile, "orbit-runner").body


def written_files(body: str) -> dict[str, str]:
    return {
        found["path"]: found["text"].replace("\\n", "\n")
        for run in stage_runs(body)
        for found in WRITTEN_FILE.finditer(run)
    }


def isolation_override(containerfile: str) -> dict[str, object]:
    text = written_files(runner_stage(containerfile)).get(ISOLATED_CONF)
    return tomllib.loads(text) if text is not None else {}


def does_cgroup_step(script: str) -> bool:
    lines = script.splitlines()
    step = [
        "mkdir -p /sys/fs/cgroup/init",
        CGROUP_MOVE,
        'echo "+cpu +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control',
    ]
    return lines[:2] == ["#!/bin/sh", "set -eu"] and lines[-4:-1] == step


def rootless_check(script: str) -> str:
    lines = script.splitlines()
    return "\n".join([*lines[: lines.index(STORAGE_STEP_START)], "echo started\n"])


def storage_step(script: str) -> str:
    lines = script.splitlines()
    first, after = lines.index(STORAGE_STEP_START), lines.index("mkdir -p /sys/fs/cgroup/init")
    return "\n".join(["set -eu", *lines[first:after], ""])


def run_storage_step(tmp_path: Path, *, mounts: bool) -> str:
    tools = tmp_path / "tools"
    tools.mkdir()
    for name, status in (("mount", 0 if mounts else 32), ("umount", 0)):
        (tools / name).write_text(f"#!/bin/sh\nexit {status}\n")
        (tools / name).chmod(0o755)
    conf = tmp_path / "storage.conf"
    conf.write_text(FUSE_SETTINGS)
    (tmp_path / "step").write_text(
        storage_step(launchers(runner_stage(CONTAINERFILE))[RUNNER_START])
    )
    subprocess.run(
        ["sh", str(tmp_path / "step")],
        env={
            "PATH": f"{tools}:{os.environ['PATH']}",
            "ORBIT_RUNNER_STORAGE": str(tmp_path / "store"),
            "ORBIT_RUNNER_STORAGE_CONF": str(conf),
        },
        check=True,
        timeout=30,
    )
    return conf.read_text()


def run_rootless_check(tmp_path: Path, uid_map: str) -> subprocess.CompletedProcess[str]:
    script = launchers(runner_stage(CONTAINERFILE))[RUNNER_START]
    (tmp_path / "uid_map").write_text(uid_map)
    (tmp_path / "check").write_text(rootless_check(script))
    return subprocess.run(
        ["sh", str(tmp_path / "check")],
        env={"ORBIT_RUNNER_UID_MAP": str(tmp_path / "uid_map")},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_the_runner_stage_builds_on_the_podman_image_the_test_podman_pins() -> None:
    assert named_stage(CONTAINERFILE, "orbit-runner").base == PODMAN_IMAGE
    assert re.search(rf"^    image: {re.escape(PODMAN_IMAGE)}\s", HABITAT_DEV, re.M)


def test_the_runner_stage_copies_orbits_bundle_and_launcher() -> None:
    assert stage_steps(CONTAINERFILE, "orbit-runner", "COPY") == [
        "--from=orbit-bundle /opt/orbit /opt/orbit"
    ]
    assert launchers(runner_stage(CONTAINERFILE))["/usr/local/bin/orbit"] == ORBIT_LAUNCHER


def test_the_runner_stage_bakes_in_exactly_s1s_isolation_override() -> None:
    assert isolation_override(CONTAINERFILE) == S1_ISOLATION


def test_the_runner_entry_script_does_s1s_cgroup_step_then_execs_orbit_runner() -> None:
    script = launchers(runner_stage(CONTAINERFILE))[RUNNER_START]
    assert does_cgroup_step(script)
    assert script.splitlines()[-1] == 'exec orbit runner "$@"'


def test_the_runner_entry_refuses_to_start_on_the_identity_map_of_rootful_podman(
    tmp_path: Path,
) -> None:
    run = run_rootless_check(tmp_path, "         0          0 4294967295\n")
    assert run.returncode == 1
    assert run.stdout == ""
    assert "rootful podman" in run.stderr
    assert "docs/serving/podman.md" in run.stderr


def test_the_runner_entry_starts_on_a_rootless_map_of_the_owners_user_and_subordinate_ids(
    tmp_path: Path,
) -> None:
    run = run_rootless_check(
        tmp_path, "         0       1000          1\n         1     100000      65536\n"
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout == "started\n"


def test_the_runner_entry_uses_the_kernels_overlay_on_a_new_store_that_can_mount_it(
    tmp_path: Path,
) -> None:
    assert run_storage_step(tmp_path, mounts=True) == NATIVE_SETTINGS
    assert sorted(path.name for path in (tmp_path / "store").iterdir()) == [NATIVE_MARK]


def test_the_runner_entry_keeps_fuse_overlayfs_where_the_kernels_overlay_cant_mount(
    tmp_path: Path,
) -> None:
    assert run_storage_step(tmp_path, mounts=False) == FUSE_SETTINGS
    assert list((tmp_path / "store").iterdir()) == []


def test_the_runner_entry_keeps_fuse_overlayfs_on_a_store_it_already_filled(
    tmp_path: Path,
) -> None:
    (tmp_path / "store" / "overlay" / "l" / "ABC").mkdir(parents=True)
    assert run_storage_step(tmp_path, mounts=True) == FUSE_SETTINGS
    assert sorted(path.name for path in (tmp_path / "store").iterdir()) == ["overlay"]


def test_the_runner_entry_uses_the_kernels_overlay_on_a_store_podman_reset(
    tmp_path: Path,
) -> None:
    overlay = tmp_path / "store" / "overlay"
    (overlay / "l").mkdir(parents=True)
    (overlay / ".has-mount-program").touch()
    assert run_storage_step(tmp_path, mounts=True) == NATIVE_SETTINGS
    assert sorted(path.name for path in overlay.iterdir()) == ["l"]


def test_the_runner_entry_stays_on_the_kernels_overlay_in_a_store_it_marked(
    tmp_path: Path,
) -> None:
    (tmp_path / "store" / "overlay" / "l" / "ABC").mkdir(parents=True)
    (tmp_path / "store" / NATIVE_MARK).touch()
    assert run_storage_step(tmp_path, mounts=True) == NATIVE_SETTINGS


def test_the_runner_entry_reads_proc_self_uid_map_unless_told_otherwise() -> None:
    script = launchers(runner_stage(CONTAINERFILE))[RUNNER_START]
    assert '"${ORBIT_RUNNER_UID_MAP:-/proc/self/uid_map}"' in rootless_check(script)


def test_the_runner_stage_starts_with_its_entry_script_as_root_keeping_podmans_storage() -> None:
    [entrypoint] = stage_steps(CONTAINERFILE, "orbit-runner", "ENTRYPOINT")
    assert json.loads(entrypoint) == [RUNNER_START]
    assert stage_steps(CONTAINERFILE, "orbit-runner", "VOLUME") == ["/var/lib/containers"]
    assert stage_steps(CONTAINERFILE, "orbit-runner", "CMD") == ["[]"]
    assert final_user(runner_stage(CONTAINERFILE)) == ""


PODMAN_REMOTE = "/usr/local/bin/podman-remote"
PINNED_SHA256 = re.compile(r"^ARG PODMAN_REMOTE_SHA256_(?P<arch>AMD64|ARM64)=[0-9a-f]{64}$", re.M)
CHECKSUM_CHECK = 'echo "${checksum} ${work}/${package}" | sha256sum -c -'


def podman_remote_install(containerfile: str) -> str:
    runs = stage_runs(named_stage(containerfile, "toolchain").body)
    return next((run for run in runs if PODMAN_REMOTE in run), "")


def checks_podman_remote_before_installing(install: str) -> bool:
    downloaded = install.find("releases/download/v${PODMAN_REMOTE_VERSION}/")
    checked, installed = install.find(CHECKSUM_CHECK), install.find(PODMAN_REMOTE)
    unpacked = install.find('tar -xzf "${work}/${package}"')
    pinned = all(
        f'{machine}) arch={arch.lower()}; checksum="${{PODMAN_REMOTE_SHA256_{arch}}}"' in install
        for machine, arch in (("x86_64", "AMD64"), ("aarch64", "ARM64"))
    )
    return pinned and -1 < downloaded < checked < unpacked < installed


def test_the_toolchain_pins_podman_remote_at_the_runners_minor_version() -> None:
    body = named_stage(HABITAT_CONTAINERFILE, "toolchain").body
    version = re.search(r"^ARG PODMAN_REMOTE_VERSION=(\d+\.\d+)\.\d+$", body, re.M)
    assert version
    assert PODMAN_IMAGE.endswith(f":v{version[1]}")
    assert {found["arch"] for found in PINNED_SHA256.finditer(body)} == {"AMD64", "ARM64"}


def test_the_toolchain_checks_podman_remote_against_its_pinned_sha256_before_installing_it() -> (
    None
):
    assert checks_podman_remote_before_installing(podman_remote_install(HABITAT_CONTAINERFILE))


AUTH_FILE = "/run/orbit-auth/auth.json"
RUNNER_COMMAND = [
    "--socket",
    "/run/orbit/runner.sock",
    "--checkouts",
    f"{STATE}/checkouts",
    "--homes",
    f"{STATE}/homes",
    "--mirrors",
    f"{STATE}/mirrors",
    "--contracts",
    f"{STATE}/contracts",
    "--workspaces",
    "${ORBIT_PROJECTS}",
    "--owner-id",
    "0",
    "--gateway-image",
    "localhost/orbit:latest",
    "--auth-file",
    AUTH_FILE,
]


def test_the_runner_is_built_from_the_containerfiles_runner_stage() -> None:
    assert RUNNER["build"] == {
        "context": "..",
        "dockerfile": "deploy/Containerfile",
        "target": "orbit-runner",
    }
    assert RUNNER["image"] == "orbit-runner"


def test_the_runner_runs_with_exactly_s1s_options_and_is_not_privileged() -> None:
    options = {key: RUNNER[key] for key in ("userns_mode", "devices", "cap_add", "security_opt")}
    assert options == {
        "userns_mode": "host",
        "devices": ["/dev/fuse"],
        "cap_add": ["SYS_ADMIN", "NET_ADMIN", "SYS_PTRACE"],
        "security_opt": ["unmask=/sys/fs/cgroup", "unmask=/proc/*"],
    }
    assert "privileged" not in RUNNER


def test_the_runner_runs_orbit_runner_on_orbits_roots_as_the_owner_with_orbits_gateway() -> None:
    assert RUNNER["command"] == RUNNER_COMMAND


def test_the_runner_takes_nothing_from_env_and_blanks_podmans_user_namespace() -> None:
    assert "env_file" not in RUNNER
    assert RUNNER["environment"] == {"PODMAN_USERNS": ""}


def test_the_runner_mounts_the_shared_directories_its_socket_storage_and_projects_alone() -> None:
    assert mounts(RUNNER) == SHARED_VOLUMES | SOCKET | {
        "/var/lib/containers": Mount("volume", "runner-storage"),
        "${ORBIT_PROJECTS}": Mount("bind", "${ORBIT_PROJECTS}", read_only=True),
        AUTH_FILE: Mount("bind", "${ORBIT_REGISTRIES_AUTH:-/dev/null}", read_only=True),
    }


def test_the_runner_is_on_the_edge_network_with_orbit_whose_mcp_server_its_gateways_reach() -> None:
    assert RUNNER["networks"] == ["edge"]
    assert "edge" in ORBIT["networks"]


def test_the_runners_memory_is_bounded_by_an_env_setting_with_a_default() -> None:
    assert RUNNER["mem_limit"] == "${ORBIT_RUNNER_MEMORY:-8g}"


def test_the_runner_runs_under_an_init_that_reaps_the_processes_its_podman_leaves() -> None:
    assert RUNNER["init"] is True


def test_the_collector_runs_chainguards_image_archiving_every_log_in_your_folder_as_your_user() -> (
    None
):
    collector = COMPOSE_SERVICES["otel-collector"]
    assert collector["image"] == "cgr.dev/chainguard/opentelemetry-collector-contrib:latest"
    assert collector["command"] == ["--config=/etc/otelcol-contrib/config.yaml"]
    assert collector["user"] == "${UID:-1000}:${GID:-1000}"
    assert mounts(collector) == {
        "/etc/otelcol-contrib/config.yaml": Mount(
            "bind", "./observability/otel-collector.yaml", read_only=True
        ),
        "/archive": Mount("bind", "${ORBIT_TELEMETRY_ARCHIVE:-./telemetry-archive}"),
    }


LOAD_IMAGES = ROOT / "deploy" / "load-images.sh"
LOADED_IMAGES = (
    "localhost/orbit:latest",
    "localhost/orbit-tools:latest",
    "localhost/orbit-bootstrap:latest",
)
CHAINGUARD = "cgr.dev/chainguard"
MIRROR = "mirror.example.com/chainguard"
LOAD = "podman-compose exec -T runner podman load"
LOAD_STAND_IN = """#!/bin/sh
printf '%s %s\\n' "${0##*/}" "$*" >> "$LOAD_LOG"
case "$*" in
    *"$LOAD_FAIL"*) [ -n "$LOAD_FAIL" ] && exit 1 ;;
esac
case "$*" in
    *"image inspect"*)
        for image; do :; done
        ids=$LOAD_BEFORE
        grep -q 'podman load$' "$LOAD_LOG" && ids=$LOAD_AFTER
        id=$(sed -n "s|^$image ||p" "$ids")
        [ -n "$id" ] || exit 125
        printf '%s\n' "$id" ;;
esac
exit 0
"""


@dataclass(frozen=True)
class LoadRun:
    status: int
    output: str
    commands: list[str]


def run_load_images(
    tmp_path: Path,
    failing: str = "",
    env: str | None = None,
    before: Mapping[str, str] | None = None,
    after: Mapping[str, str] | None = None,
) -> LoadRun:
    """Run ``load-images.sh`` with stand-ins for podman and podman-compose, those holding
    ``failing`` failing. The runner's ``image inspect`` answers each image's id from ``before``
    until a load has run and from ``after`` once one has, failing for an image missing there."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    shutil.copy2(LOAD_IMAGES, deploy / LOAD_IMAGES.name)
    if env is not None:
        (deploy / ".env").write_text(env)
    bin_dir = make_load_bin(tmp_path)
    log = tmp_path / "load.log"
    log.touch()
    write_image_ids(tmp_path / "before.ids", before or {})
    write_image_ids(tmp_path / "after.ids", after or {})
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, str(deploy / LOAD_IMAGES.name)],
        env={
            "PATH": str(bin_dir),
            "LOAD_LOG": str(log),
            "LOAD_FAIL": failing,
            "LOAD_BEFORE": str(tmp_path / "before.ids"),
            "LOAD_AFTER": str(tmp_path / "after.ids"),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    commands = log.read_text().splitlines()
    return LoadRun(finished.returncode, finished.stdout + finished.stderr, commands)


def make_load_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("podman", "podman-compose"):
        (bin_dir / name).write_text(LOAD_STAND_IN)
        (bin_dir / name).chmod(0o755)
    for tool in ("dirname", "cat", "sed", "tail", "grep"):
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    return bin_dir


def write_image_ids(path: Path, ids: Mapping[str, str]) -> None:
    path.write_text("".join(f"{image} {image_id}\n" for image, image_id in ids.items()))


def test_load_images_builds_the_tools_and_bootstrap_images_then_loads_three_into_the_runner(
    tmp_path: Path,
) -> None:
    run = run_load_images(tmp_path)
    assert run.status == 0, run.output
    assert load_builds(run) == [
        "podman build --target orbit-tools -t localhost/orbit-tools:latest"
        f" --build-arg CHAINGUARD_REGISTRY={CHAINGUARD} -f Containerfile ..",
        "podman build --target bootstrap -t localhost/orbit-bootstrap:latest"
        f" --build-arg CHAINGUARD_REGISTRY={CHAINGUARD} -f Containerfile ..",
    ]
    saves = [command for command in run.commands if command.startswith("podman save ")]
    assert saves == [f"podman save {image}" for image in LOADED_IMAGES]
    assert run.commands.count(LOAD) == len(LOADED_IMAGES)


def load_builds(run: LoadRun) -> list[str]:
    return [command for command in run.commands if command.startswith("podman build ")]


@pytest.mark.parametrize(
    ("env", "registry"),
    [
        (f"UID=1000\nORBIT_CHAINGUARD_REGISTRY={MIRROR}\n", MIRROR),
        (f"ORBIT_CHAINGUARD_REGISTRY={CHAINGUARD}\nORBIT_CHAINGUARD_REGISTRY={MIRROR}\n", MIRROR),
        ("UID=1000\n# ORBIT_CHAINGUARD_REGISTRY=cgr.dev/chainguard\n", CHAINGUARD),
        ("ORBIT_CHAINGUARD_REGISTRY=\n", CHAINGUARD),
    ],
)
def test_load_images_builds_from_the_chainguard_registry_env_names_or_chainguards_own(
    tmp_path: Path, env: str | None, registry: str
) -> None:
    run = run_load_images(tmp_path, env=env)
    assert run.status == 0, run.output
    builds = load_builds(run)
    assert len(builds) == 2
    assert all(f" --build-arg CHAINGUARD_REGISTRY={registry} " in build for build in builds)


def test_load_images_fails_clearly_loading_nothing_when_the_runner_is_down(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="exec -T runner podman version")
    assert run.status != 0
    assert "the runner isn't up" in run.output
    assert not [command for command in run.commands if "save" in command or "build" in command]


def test_load_images_fails_when_orbits_image_was_never_built(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="image exists")
    assert run.status != 0
    assert "podman-compose build orbit" in run.output
    assert not [command for command in run.commands if "save" in command]


OLD_IDS = {image: f"old-{index}" for index, image in enumerate(LOADED_IMAGES)}
NEW_IDS = {image: f"new-{index}" for index, image in enumerate(LOADED_IMAGES)}


def select_commands(run: LoadRun, text: str) -> list[str]:
    return [command for command in run.commands if text in command]


def removals(run: LoadRun) -> list[str]:
    return select_commands(run, " podman rmi ")


PRUNE = "podman image prune --force --filter label=io.orbit.stack=true --filter until=24h"
RUNNER_PRUNE = (
    "podman-compose exec -T runner podman image prune --force"
    f" --filter label=io.orbit.stack=true --filter label!={RUNNER_LABEL} --filter until=24h"
)


def test_load_images_carries_on_when_the_prune_fails(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing=PRUNE.removeprefix("podman "))
    assert run.status == 0, run.output
    assert "Couldn't remove orbit's older images;" in run.output
    assert select_commands(run, "prune") == [RUNNER_PRUNE, PRUNE]


def test_load_images_carries_on_when_the_runners_prune_fails(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="runner podman image prune")
    assert run.status == 0, run.output
    assert "Couldn't remove orbit's older images from the runner; carrying on." in run.output
    assert run.commands[-1] == PRUNE


def test_the_images_each_rebuild_replaces_are_labelled_for_the_prune() -> None:
    label = "LABEL io.orbit.stack=true"
    labelled = [stage.name for stage in stages(CONTAINERFILE) if label in stage.body]
    assert labelled == ["orbit-bundle", "orbit-runner", "web-assets", "web", ""]


def test_load_images_removes_what_the_loads_replaced_then_prunes_orbits_old_images_runner_and_host(
    tmp_path: Path,
) -> None:
    run = run_load_images(tmp_path, before=OLD_IDS, after=NEW_IDS)
    assert run.status == 0, run.output
    assert removals(run) == [
        f"podman-compose exec -T runner podman rmi {image_id}" for image_id in OLD_IDS.values()
    ]
    last_load = len(run.commands) - run.commands[::-1].index(LOAD)
    assert run.commands.index(removals(run)[0]) >= last_load
    assert select_commands(run, "prune") == [RUNNER_PRUNE, PRUNE]
    assert run.commands.index(RUNNER_PRUNE) > run.commands.index(removals(run)[-1])
    assert run.commands[-1] == PRUNE
    assert select_commands(run, "image inspect") == [
        f"podman-compose exec -T runner podman image inspect --format {{{{.Id}}}} {image}"
        for image in LOADED_IMAGES * 2
    ]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({}, NEW_IDS),
        (OLD_IDS, OLD_IDS),
    ],
    ids=["first load", "unchanged"],
)
def test_load_images_removes_nothing_when_no_tag_moved(
    tmp_path: Path, before: dict[str, str], after: dict[str, str]
) -> None:
    run = run_load_images(tmp_path, before=before, after=after)
    assert run.status == 0, run.output
    assert removals(run) == []


def test_load_images_removes_only_the_image_whose_tag_moved(tmp_path: Path) -> None:
    tools = "localhost/orbit-tools:latest"
    run = run_load_images(tmp_path, before=OLD_IDS, after=OLD_IDS | {tools: NEW_IDS[tools]})
    assert run.status == 0, run.output
    assert removals(run) == [f"podman-compose exec -T runner podman rmi {OLD_IDS[tools]}"]


def test_load_images_carries_on_when_a_replaced_image_is_still_in_use(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="podman rmi", before=OLD_IDS, after=NEW_IDS)
    assert run.status == 0, run.output
    assert len(removals(run)) == len(LOADED_IMAGES)
    assert "Loaded orbit's images into the runner." in run.output


def test_load_images_stops_at_a_load_that_fails_removing_nothing(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="podman load", before=OLD_IDS, after=NEW_IDS)
    assert run.status != 0
    assert run.commands.count(LOAD) == 1
    assert removals(run) == []


HABITAT_DEV_SERVICES = yaml.safe_load(HABITAT_DEV)["services"]
TEST_PODMAN_VOLUMES = {
    "/run/podman-test": Mount("volume", "podman-test-sock"),
    "/var/lib/orbit-test": Mount("volume", "podman-test-scratch"),
}
TEST_PODMAN_OPTIONS = [
    "--test-socket",
    "/run/podman-test/podman.sock",
    "--test-scratch",
    "/var/lib/orbit-test",
]


def test_the_habitat_dev_runner_repeats_the_base_command_and_adds_the_test_podman() -> None:
    assert HABITAT_DEV_SERVICES["runner"]["command"] == [*RUNNER_COMMAND, *TEST_PODMAN_OPTIONS]


def test_the_habitat_dev_runner_mounts_the_test_podmans_socket_and_scratch_alone() -> None:
    assert mounts(HABITAT_DEV_SERVICES["runner"]) == TEST_PODMAN_VOLUMES


def test_the_habitat_dev_override_gives_orbit_none_of_the_test_podman() -> None:
    assert "orbit" not in HABITAT_DEV_SERVICES
    assert "ORBIT_TEST_CONTAINER_HOST" not in HABITAT_DEV


def read_test_podman_files(compose: str) -> dict[str, str]:
    script = yaml.safe_load(compose)["services"]["podman-test"]["command"][-1]
    return {
        match["path"]: match["text"].replace("\\n", "\n") for match in WRITTEN_FILE.finditer(script)
    }


def read_test_podman_isolation(compose: str) -> dict[str, object]:
    text = read_test_podman_files(compose).get(ISOLATED_CONF)
    return tomllib.loads(text) if text is not None else {}


def read_test_podman_drop_ins(compose: str) -> dict[str, object]:
    return {
        table: settings
        for path, text in sorted(read_test_podman_files(compose).items())
        if path.startswith(CONTAINERS_CONF_D)
        for table, settings in tomllib.loads(text).items()
    }


CONTAINERS_CONF_D = "/etc/containers/containers.conf.d/"
TEST_PODMAN_ISOLATION = {"containers": {**S1_ISOLATION["containers"], "netns": "none"}}


def test_the_test_podmans_containers_get_no_network_by_default() -> None:
    assert read_test_podman_isolation(HABITAT_DEV) == TEST_PODMAN_ISOLATION


def test_the_test_podman_ends_exec_monitors_a_second_after_exit_beside_its_isolation() -> None:
    assert read_test_podman_drop_ins(HABITAT_DEV) == {
        **TEST_PODMAN_ISOLATION,
        "engine": {"exit_command_delay": 1},
    }


def test_no_compose_service_claims_a_process_limit_podman_compose_ignores() -> None:
    services = [*COMPOSE_SERVICES.values(), *HABITAT_DEV_SERVICES.values()]
    assert [service for service in services if "pids_limit" in service] == []
    assert [service for service in services if "deploy" in service] == []


LIMIT_PROCESSES = ROOT / "deploy" / "limit-processes.sh"
PROCESS_LIMITS = ROOT / "deploy" / "process-limits.sh"
LIMIT_STAND_IN = """#!/bin/sh
PROJECT=label=io.podman.compose.project=deploy
printf '%s\\n' "$*" >> "$LIMIT_LOG"
case "$*" in
    "ps -q --filter $PROJECT --filter label=com.docker.compose.service=runner")
        printf '%s\\n' $LIMIT_RUNNER ;;
    "ps -q --filter $PROJECT --filter label=com.docker.compose.service=podman-test")
        printf '%s\\n' $LIMIT_TEST ;;
esac
"""
"""A stand-in podman, logging each call: the project's runner is ``LIMIT_RUNNER``'s ids and its test
Podman ``LIMIT_TEST``'s."""


@dataclass(frozen=True)
class LimitRun:
    status: int
    output: str
    updates: list[str]


def run_limit_processes(
    tmp_path: Path,
    running: Mapping[str, str],
    env_file: str | None = None,
    environment: Mapping[str, str] | None = None,
) -> LimitRun:
    """Run ``limit-processes.sh`` from a ``deploy/`` with ``env_file`` as its ``.env``, beside a
    stand-in podman whose running services' ids ``running`` gives by service."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    shutil.copy2(LIMIT_PROCESSES, deploy / LIMIT_PROCESSES.name)
    shutil.copy2(PROCESS_LIMITS, deploy / PROCESS_LIMITS.name)
    if env_file is not None:
        (deploy / ".env").write_text(env_file)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "podman").write_text(LIMIT_STAND_IN)
    (bin_dir / "podman").chmod(0o755)
    for tool in ("dirname", "grep", "tail", "tr"):
        found = shutil.which(tool)
        assert found is not None, tool
        (bin_dir / tool).symlink_to(found)
    log = tmp_path / "limit.log"
    log.touch()
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, str(deploy / LIMIT_PROCESSES.name)],
        env={
            "PATH": str(bin_dir),
            "LIMIT_LOG": str(log),
            "LIMIT_RUNNER": running.get("runner", ""),
            "LIMIT_TEST": running.get("podman-test", ""),
            **(environment or {}),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    updates = [call for call in log.read_text().splitlines() if call.startswith("update ")]
    return LimitRun(finished.returncode, finished.stdout + finished.stderr, updates)


def test_limit_processes_sets_the_runners_limit_to_4096_unless_orbit_runner_pids_is_set(
    tmp_path: Path,
) -> None:
    run = run_limit_processes(tmp_path, {"runner": "r1"}, env_file="UID=1000\n")
    assert run.status == 0, run.output
    assert run.updates == ["update --pids-limit 4096 r1"]


@pytest.mark.parametrize(
    ("env_file", "environment", "limit"),
    [
        ("ORBIT_RUNNER_PIDS=2000\nORBIT_RUNNER_PIDS=6000\n", {}, "6000"),
        ("ORBIT_RUNNER_PIDS=6000\n", {"ORBIT_RUNNER_PIDS": "8000"}, "8000"),
        ("# ORBIT_RUNNER_PIDS=6000\n", {}, "4096"),
        ('ORBIT_RUNNER_PIDS="6000"\n', {}, "6000"),
        ("ORBIT_RUNNER_PIDS='6000'\r\n", {}, "6000"),
        ("  ORBIT_RUNNER_PIDS=6000\n", {}, "6000"),
    ],
)
def test_limit_processes_sets_the_runners_limit_orbit_runner_pids_names_as_compose_would(
    tmp_path: Path, env_file: str, environment: Mapping[str, str], limit: str
) -> None:
    run = run_limit_processes(tmp_path, {"runner": "r1"}, env_file, environment)
    assert run.status == 0, run.output
    assert run.updates == [f"update --pids-limit {limit} r1"]


def test_limit_processes_sets_the_test_podmans_limit_to_4096_when_it_is_up(tmp_path: Path) -> None:
    run = run_limit_processes(
        tmp_path, {"runner": "r1", "podman-test": "t1"}, environment={"ORBIT_RUNNER_PIDS": "6000"}
    )
    assert run.status == 0, run.output
    assert run.updates == ["update --pids-limit 6000 r1", "update --pids-limit 4096 t1"]


def test_limit_processes_fails_setting_nothing_when_the_runner_is_down(tmp_path: Path) -> None:
    run = run_limit_processes(tmp_path, {"podman-test": "t1"})
    assert run.status == 1
    assert "the runner isn't up" in run.output
    assert run.updates == []


COMPOSE_UP = "podman-compose up -d"
PARAGRAPH_BREAK = re.compile(r"\n\s*\n|\n(?=\|)")
INLINE_SPAN = re.compile(r"`([^`]+)`")
UP_MENTIONS = (
    "always start the whole stack with `podman-compose up -d`, never single services",
    "after `podman-compose up -d`, as podman-compose 1.3.0 passes none on",
    "it checks the stack `podman-compose up -d` started from",
    "start the stack whole, with `podman-compose up -d`, never single services",
    "run after `podman-compose up -d`, sets the runner's",
    "run it after each `podman-compose up -d`;",
    "starts the runner (`podman-compose up -d runner`) unless it's up",
    "so `podman-compose up -d orbit` applies it, where a restart doesn't",
)


def documented_up_texts() -> dict[str, str]:
    telemetry = {
        str(path.relative_to(ROOT)): path.read_text()
        for path in (ROOT / "docs" / "telemetry").glob("*.md")
    }
    docs = {path: text for path, text in deploy_texts().items() if path.endswith(".md")}
    return docs | telemetry


def split_paragraphs(text: str) -> list[str]:
    return [" ".join(paragraph.split()) for paragraph in PARAGRAPH_BREAK.split(text)]


def read_span_up(prose: str, span: re.Match[str]) -> str:
    following = prose[span.end() :].split(COMPOSE_UP, 1)[0]
    return span[1] if "&&" in span[1] else f"{span[1]} {following}"


def find_span_ups(paragraph: str) -> list[str]:
    prose = functools.reduce(
        lambda kept, mention: kept.replace(mention, " "), UP_MENTIONS, paragraph
    )
    return [
        read_span_up(prose, span) for span in INLINE_SPAN.finditer(prose) if COMPOSE_UP in span[1]
    ]


def find_documented_ups(text: str) -> list[str]:
    blocks = [block for block in SH_BLOCK.findall(text) if COMPOSE_UP in block]
    paragraphs = split_paragraphs(SH_BLOCK.sub("", text))
    spans = [up for paragraph in paragraphs for up in find_span_ups(paragraph)]
    return [*blocks, *spans]


def find_unlimited_ups(text: str) -> list[str]:
    return [
        command
        for command in find_documented_ups(text)
        if "limit-processes.sh" not in command.rsplit(COMPOSE_UP, 1)[1]
    ]


@pytest.mark.parametrize(
    "text",
    [
        "```sh\ncd deploy\npodman-compose up -d --build\npodman ps\n```\n",
        "```sh\n./limit-processes.sh\npodman-compose up -d\n```\n",
        "run `podman-compose build orbit && podman-compose up -d orbit` after",
        "then `podman-compose up -d runner orbit nginx` (orbit serve needs its runner)",
        "start it with `podman-compose up -d orbit\nnginx` alone",
        "start it with `podman-compose up -d`.\n\nThen run `deploy/limit-processes.sh`.",
        "| a | `podman-compose up -d` |\n| b | `./limit-processes.sh` |",
        "`podman-compose up -d`, then `./limit-processes.sh`, then `podman-compose up -d orbit`",
        "run `./limit-processes.sh && podman-compose up -d`, then `./limit-processes.sh`",
    ],
)
def test_a_documented_up_without_the_limit_step_after_it_is_caught(text: str) -> None:
    assert find_unlimited_ups(text) != []


@pytest.mark.parametrize(
    "text",
    [
        "start `podman-compose up -d orbit nginx`, which starts the runner,\n"
        "then run `deploy/limit-processes.sh`.",
        "run `podman-compose up -d && ./limit-processes.sh`",
        "With podman-compose,\nalways start the whole stack with `podman-compose up -d`, never\n"
        "single services.",
    ],
)
def test_a_documented_up_with_the_limit_step_later_in_its_paragraph_or_a_prose_mention_passes(
    text: str,
) -> None:
    assert find_unlimited_ups(text) == []


def test_every_documented_up_is_followed_by_the_limit_step() -> None:
    docs = documented_up_texts()
    unlimited = {path: ups for path, text in docs.items() if (ups := find_unlimited_ups(text))}
    assert "docs/telemetry/observability-stack.md" in docs
    assert unlimited == {}


@pytest.mark.parametrize(
    ("path", "step", "without"),
    [
        ("README.md", "nginx && ./limit-processes.sh", "nginx"),
        ("docs/telemetry/observability-stack.md", "then `deploy/limit-processes.sh`", "then"),
    ],
)
def test_a_documented_limit_step_removed_is_caught(path: str, step: str, without: str) -> None:
    text = documented_up_texts()[path]
    assert step in text
    assert find_unlimited_ups(text.replace(step, without)) != []


def test_every_allowed_prose_mention_of_an_up_is_in_the_docs() -> None:
    prose = " ".join(split_paragraphs("\n\n".join(documented_up_texts().values())))
    assert [mention for mention in UP_MENTIONS if mention not in prose] == []


def test_the_test_podman_chooses_its_storage_as_the_runner_does() -> None:
    script = yaml.safe_load(HABITAT_DEV)["services"]["podman-test"]["command"][-1]
    step = storage_step(launchers(runner_stage(CONTAINERFILE))[RUNNER_START])

    assert step.removeprefix("set -eu\n") in script.replace("$$", "$")
    assert script.index(NATIVE_MARK) < script.index("podman system service")


def test_the_smoke_script_finds_services_by_the_label_compose_gives_them() -> None:
    smoke = SMOKE.read_text()
    assert smoke.count('--filter "label=com.docker.compose.service=$1"') == 2
    assert "io.podman.compose.service" not in smoke


def test_the_smoke_stack_check_proves_the_habitat_runs_a_task_and_checks_the_runner(
    tmp_path: Path,
) -> None:
    ran = run_stack(tmp_path, "ORBIT_PROJECTS=/projects\n", {})
    assert ran.status == 0, ran.errors
    assert "PASS stack" in ran.output
    calls = [call.removeprefix("deploy ") for call in ran.composed]
    assert calls[0] == "exec -T orbit orbit habitat build /projects/orbit"
    assert re.fullmatch(
        r"exec -T orbit orbit batch start /tmp/orbit-smoke-\d+/batch\.toml --follow", calls[3]
    )
    assert re.fullmatch(r"exec -T orbit orbit batch status smoke-\d+", calls[4])
    assert re.fullmatch(r"exec -T orbit orbit batch delete smoke-\d+", calls[5])
    assert calls[6] == (
        "exec -T runner podman ps --filter label=orbit.started-by"
        ' --format {{.ID}} {{index .Labels "orbit.started-by"}}'
    )
    assert all(call.startswith("deploy ") for call in ran.composed)


def test_the_smoke_stack_task_is_a_one_stage_batch_over_the_repository(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, SMOKE_PROJECTS)
    assert ran.written.startswith("/projects/orbit\n")
    batch = tomllib.loads(ran.written.removeprefix("/projects/orbit\n"))
    assert batch["repos"] == "repos.txt"
    [stage] = batch["stages"]
    assert "'smoke test' to docs/log.md" in stage["goal"]


def test_the_smoke_stack_check_takes_the_repository_smoke_repository_names(
    tmp_path: Path,
) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "SMOKE_REPOSITORY": "/elsewhere/orbit"})
    assert ran.composed[0] == "deploy exec -T orbit orbit habitat build /elsewhere/orbit"


def test_the_smoke_stack_check_fails_without_a_repository(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {})
    assert ran.status == 1
    assert "FAIL stack" in ran.output
    assert "set SMOKE_REPOSITORY" in ran.errors
    assert ran.composed == []


def test_the_smoke_stack_check_fails_when_the_runner_is_down(tmp_path: Path) -> None:
    ran = run_stack(
        tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_RUNNER": "Exited (1) 2 minutes ago"}
    )
    assert ran.status == 1
    assert "the runner isn't up" in ran.errors
    assert ran.composed == []


def test_the_smoke_stack_check_fails_when_the_habitat_isnt_proven(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_BUILD": "1"})
    assert ran.status == 1
    assert "orbit habitat build /projects/orbit didn't prove its habitat" in ran.errors
    assert not [call for call in ran.composed if "batch" in call]


def test_the_smoke_stack_check_fails_when_the_batch_fails(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_START": "1"})
    assert ran.status == 1
    assert "--follow failed with status 1" in ran.errors


@pytest.mark.parametrize(
    "status",
    [
        word_smoke_status("finished", "failed", "no plan", 0),
        word_smoke_status("running", "running", "", 3),
    ],
    ids=["failed-with-a-reason", "running-at-a-phase"],
)
def test_the_smoke_stack_check_fails_keeping_the_batch_when_its_status_says_it_didnt_land(
    tmp_path: Path, status: str
) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_STATUS": status})
    assert ran.status == 1
    assert "didn't land: orbit batch status" in ran.errors
    assert not [call for call in ran.composed if "batch delete" in call]
    assert re.search(r"until orbit batch delete smoke-\d+", ran.errors)


def test_the_smoke_stack_check_fails_when_its_batch_cant_be_deleted(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_DELETE": "1"})
    assert ran.status == 1
    assert re.search(r"couldn't delete the batch smoke-\d+", ran.errors)


TIMED_OUT = '#!/bin/sh\necho "$@" >> "$STANDIN_LOGS/timeout.log"\nexit 124\n'
"""A stand-in ``timeout`` whose time runs out at once, logging its arguments."""


def test_the_smoke_stack_check_stops_waiting_for_the_task_at_its_timeout(tmp_path: Path) -> None:
    ran = run_stack(
        tmp_path, None, {**SMOKE_PROJECTS, "SMOKE_TASK_TIMEOUT": "1"}, {"timeout": TIMED_OUT}
    )
    assert ran.status == 1
    assert "didn't land within 1 seconds (SMOKE_TASK_TIMEOUT)" in ran.errors
    [limited] = (tmp_path / "logs" / "timeout.log").read_text().splitlines()
    assert limited.startswith("1 podman-compose exec -T orbit orbit batch start ")


def test_the_smoke_stack_check_refuses_a_timeout_that_isnt_whole_seconds(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "SMOKE_TASK_TIMEOUT": "30m"})
    assert ran.status == 1
    assert "SMOKE_TASK_TIMEOUT must be a whole number of seconds" in ran.errors
    assert not [call for call in ran.composed if "batch" in call]


def test_the_smoke_stack_task_waits_half_an_hour_by_default() -> None:
    assert "limit=${SMOKE_TASK_TIMEOUT:-1800}" in SMOKE.read_text()


def test_the_smoke_stack_check_fails_naming_every_container_serve_left(tmp_path: Path) -> None:
    leftover = (
        "0123abcd serve-0123456789abcdef\n4567cdef chat-0123456789abcdef\n"
        "89abcdef serve-fedcba9876543210\n"
    )
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_LEFTOVER": leftover})
    assert ran.status == 1
    assert "left running in the runner: 0123abcd 89abcdef\n" in ran.errors


def test_the_smoke_stack_check_passes_with_only_a_chats_containers_in_the_runner(
    tmp_path: Path,
) -> None:
    leftover = "4567cdef chat-0123456789abcdef\n"
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_LEFTOVER": leftover})
    assert ran.status == 0, ran.errors
    assert "PASS stack" in ran.output
