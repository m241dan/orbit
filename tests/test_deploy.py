"""The container files in ``deploy/``, read as text: they match orbit and keep secrets out."""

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

import pytest
import yaml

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

ROOT = Path(__file__).resolve().parent.parent
CONTAINERFILE = (ROOT / "deploy" / "Containerfile").read_text()
COMPOSE_FILE = (ROOT / "deploy" / "compose.yaml").read_text()
DEPLOY_README = (ROOT / "deploy" / "README.md").read_text()
CONTAINERIGNORE = (ROOT / ".containerignore").read_text()
SERVING = ROOT / "docs" / "serving"
CONTAINER_DOC = (SERVING / "container.md").read_text()
SMOKE_DOC = (SERVING / "smoke-test.md").read_text()
SMOKE = ROOT / "deploy" / "smoke.sh"
ENV_EXAMPLE = (ROOT / "deploy" / ".env.example").read_text()
WEB_PACKAGE = json.loads((ROOT / "web" / "package.json").read_text())

SHORT_MOUNT = re.compile(
    r"^\s+- (?P<source>\$\{[^}]+\}|[^\s:\"]+)"
    r":(?P<target>\$\{[^}\s]+\}|/[^\s:]+)(?P<read_only>:ro)?$",
    re.M,
)
SECRET = re.compile(r"\.env|token|key|\.pem", re.I)
PRIVATE_PYTHON = "/opt/orbit/.venv/bin/python"


def service_text(compose: str, name: str) -> str:
    """The lines of the service ``name`` in ``compose``, up to the next service or top-level key,
    with the comments that follow it."""
    found = re.search(rf"^  {re.escape(name)}:\n(?P<body>(?:(?:    .*|\s*|#.*)\n)*)", compose, re.M)
    assert found, f"compose has no service {name}"
    return found["body"]


COMPOSE = service_text(COMPOSE_FILE, "orbit")
"""The orbit service, which the checks below read: the other services mount things of their own,
and nginx publishes its port (see test_deploy_stack)."""


def published_ports(compose: str) -> list[str]:
    """The ports the service ``compose`` publishes under ``ports:``, as written."""
    found = re.search(r"^    ports:\n((?:      - .+\n)+)", compose, re.M)
    return re.findall(r'^      - "?([^"\n]+?)"?$', found[1], re.M) if found else []


def healthcheck(compose: str) -> str:
    """The healthcheck's command in ``compose``, or nothing without one."""
    found = re.search(r"^\s+healthcheck:\n\s+test: (.+)$", compose, re.M)
    return found.group(1) if found else ""


def private_python_healthchecks(compose: str) -> list[str]:
    """What follows orbit's Python in each healthcheck's shell command in ``compose``, commented
    included."""
    return re.findall(rf'test: \["CMD-SHELL", "{re.escape(PRIVATE_PYTHON)} (.+)$', compose, re.M)


@dataclass(frozen=True)
class Stage:
    """A Containerfile stage: its base image, its name (empty when it has none) and its body."""

    base: str
    name: str
    body: str


STAGE = re.compile(r"^FROM\s+(?P<base>\S+)(?:\s+AS\s+(?P<name>\S+))?\n", re.M | re.I)


def stages(containerfile: str) -> list[Stage]:
    """The stages of ``containerfile``, in order, each with the instructions up to the next."""
    starts = list(STAGE.finditer(containerfile))
    ends = [start.start() for start in starts[1:]] + [len(containerfile)]
    return [
        Stage(start["base"], start["name"] or "", containerfile[start.end() : end])
        for start, end in zip(starts, ends, strict=True)
    ]


def stage_names(containerfile: str) -> list[str]:
    """The names of the named stages in ``containerfile``."""
    return [stage.name for stage in stages(containerfile) if stage.name]


def global_argument(containerfile: str, name: str) -> str | None:
    """The default of the build argument ``name`` declared before the first ``FROM``, if any."""
    preamble = (
        containerfile[: first.start()] if (first := STAGE.search(containerfile)) else containerfile
    )
    found = re.search(rf"^ARG\s+{name}=(\S+)$", preamble, re.M)
    return found.group(1) if found else None


def puts_on_path(containerfile: str, directory: str) -> bool:
    """Whether ``containerfile`` sets ``PATH`` to include ``directory``."""
    return bool(
        re.search(rf"^\s*(?:ENV\s+)?PATH[=\s].*{re.escape(directory)}", containerfile, re.M)
    )


def links(instructions: str) -> dict[str, str]:
    """The target of each symbolic link ``instructions`` make with ``ln -s``, by the link's path."""
    found = re.findall(r"\bln\s+-sf?\s+(\S+)\s+(\S+)", instructions)
    return {link: target for target, link in found}


def build_argument(compose: str, name: str) -> str | None:
    """The value ``compose`` passes the build argument ``name``, if it passes one."""
    found = re.search(rf'^\s+{name}: "(.+)"$', compose, re.M)
    return found.group(1) if found else None


@dataclass(frozen=True)
class Mount:
    """A mount's type, source and whether it's read-only."""

    type: str
    source: str
    read_only: bool = False


def short_mount(source: str, read_only: bool) -> Mount:
    """The mount ``source:target`` gives: a bind for a path or a variable, else a named volume."""
    kind = "bind" if source.startswith((".", "/", "~", "${")) else "volume"
    return Mount(kind, source, read_only)


def mounts(compose: str) -> dict[str, Mount]:
    """Each mount in ``compose``, in the short syntax, by its target."""
    return {
        short["target"]: short_mount(short["source"], short["read_only"] is not None)
        for short in SHORT_MOUNT.finditer(compose)
    }


def environment_value(containerfile: str, name: str) -> str | None:
    """The value ``containerfile`` sets the environment variable ``name`` to, if it sets one."""
    found = re.search(rf"^\s*(?:ENV\s+)?{name}=(\S+?)(?:\s+\\)?$", containerfile, re.M)
    return found.group(1) if found else None


def environment(containerfile: str, name: str) -> str:
    """The value ``containerfile`` sets the environment variable ``name`` to."""
    value = environment_value(containerfile, name)
    assert value is not None, f"the Containerfile doesn't set {name}"
    return value


def copies_secret(line: str) -> bool:
    """Whether the Containerfile ``line`` copies something named like a credential."""
    return bool(re.match(r"(COPY|ADD)\s", line) and SECRET.search(line))


def secret_lines(containerfile: str) -> list[str]:
    """The lines of ``containerfile`` that copy a credential into the image or set the API key."""
    lines = [line.strip() for line in containerfile.splitlines()]
    return [line for line in lines if copies_secret(line) or "ANTHROPIC_API_KEY" in line]


def test_the_orbit_service_publishes_no_port_as_nginx_publishes_orbits() -> None:
    assert published_ports(COMPOSE) == []
    assert f"EXPOSE {ServerSettings().port}" in CONTAINERFILE


def test_a_port_the_orbit_service_publishes_is_caught() -> None:
    published = '    ports:\n      - "0.0.0.0:7433:7433"\n'
    edited = COMPOSE.replace("    restart:", f"{published}    restart:")
    assert published_ports(edited) == ["0.0.0.0:7433:7433"]


def test_the_healthcheck_asks_readyz_on_the_default_port() -> None:
    assert f"https://127.0.0.1:{ServerSettings().port}/readyz" in healthcheck(COMPOSE)


def test_a_healthcheck_on_another_path_is_caught() -> None:
    assert "/readyz" not in healthcheck(COMPOSE.replace("/readyz", "/healthz"))


def test_the_healthcheck_runs_orbits_private_python_rather_than_curl() -> None:
    assert healthcheck(COMPOSE).startswith(f'["CMD-SHELL", "{PRIVATE_PYTHON} -I -c ')
    assert "curl" not in healthcheck(COMPOSE)


def test_the_healthcheck_is_one_shell_command_as_podman_compose_misquotes_a_cmd_list() -> None:
    [command] = yaml.safe_load(f"test: {healthcheck(COMPOSE)}")["test"][1:]
    assert shlex.split(command)[:3] == [PRIVATE_PYTHON, "-I", "-c"]


def test_every_healthcheck_runs_orbits_python_isolated_from_the_bases_variables() -> None:
    found = private_python_healthchecks(COMPOSE)
    assert found
    assert all(arguments.startswith("-I -c ") for arguments in found)


def test_a_healthcheck_that_lets_in_the_bases_python_variables_is_caught() -> None:
    edited = COMPOSE.replace(f"{PRIVATE_PYTHON} -I ", f"{PRIVATE_PYTHON} ", 1)
    assert edited != COMPOSE
    assert not healthcheck(edited).startswith(f'["CMD-SHELL", "{PRIVATE_PYTHON} -I ')
    assert not all(arguments.startswith("-I ") for arguments in private_python_healthchecks(edited))


def test_a_healthcheck_with_curl_is_caught() -> None:
    edited = COMPOSE.replace(
        healthcheck(COMPOSE), '["CMD", "curl", "-fsk", "https://127.0.0.1:7433/readyz"]'
    )
    assert PRIVATE_PYTHON not in healthcheck(edited)
    assert "curl" in healthcheck(edited)


def test_the_orbit_service_ends_at_the_next_service() -> None:
    assert "otel-collector.yaml" not in COMPOSE
    assert "image: orbit\n" in COMPOSE


def test_a_missing_service_is_reported() -> None:
    with pytest.raises(AssertionError, match="no service grafana"):
        service_text("services:\n  orbit:\n    image: orbit\n", "grafana")


def test_without_a_healthcheck_there_is_no_command() -> None:
    assert healthcheck("services:\n  orbit:\n    image: orbit\n") == ""


PROJECTS = "${ORBIT_PROJECTS:?set ORBIT_PROJECTS in deploy/.env to your projects folder}"


def test_the_projects_folder_is_mounted_at_its_own_path_on_the_host() -> None:
    assert mounts(COMPOSE)["${ORBIT_PROJECTS}"] == Mount("bind", PROJECTS)


def test_a_chat_run_in_the_container_starts_in_the_projects_folder_not_orbits_home() -> None:
    assert re.search(r"^    working_dir: \$\{ORBIT_PROJECTS\}$", COMPOSE, re.M)


def test_orbit_serves_the_workspaces_its_store_remembers_rather_than_one_given() -> None:
    assert 'ENTRYPOINT ["orbit", "serve"]' in CONTAINERFILE


@pytest.mark.parametrize(
    ("variable", "source"),
    [
        ("ORBIT_STATE_DIR", "orbit-state"),
        ("CLAUDE_CONFIG_DIR", "claude-login"),
    ],
)
def test_each_volume_the_image_sets_is_mounted_writable(variable: str, source: str) -> None:
    assert mounts(COMPOSE)[environment(CONTAINERFILE, variable)] == Mount("volume", source)


@pytest.mark.parametrize(
    ("target", "source"),
    [
        ("/home/orbit/.kiro", "kiro-home"),
        ("/home/orbit/.local/share/kiro-cli", "kiro-login"),
    ],
)
def test_each_of_kiros_directories_is_a_writable_volume(target: str, source: str) -> None:
    assert target.startswith(f"{environment(CONTAINERFILE, 'HOME')}/")
    assert mounts(COMPOSE)[target] == Mount("volume", source)


def test_the_config_directory_is_a_writable_bind() -> None:
    target = environment(CONTAINERFILE, "ORBIT_CONFIG_DIR")
    assert mounts(COMPOSE)[target] == Mount("bind", "./orbit-config")


def test_the_hosts_gitconfig_is_a_read_only_bind() -> None:
    target = f"{environment(CONTAINERFILE, 'HOME')}/.gitconfig"
    assert mounts(COMPOSE)[target] == Mount("bind", "~/.gitconfig", read_only=True)


def test_a_writable_gitconfig_is_caught() -> None:
    edited = COMPOSE.replace("/home/orbit/.gitconfig:ro\n", "/home/orbit/.gitconfig\n")
    assert not mounts(edited)[f"{environment(CONTAINERFILE, 'HOME')}/.gitconfig"].read_only


def test_a_removed_mount_is_caught() -> None:
    edited = COMPOSE.replace("      - orbit-state:/home/orbit/.local/state/orbit\n", "")
    assert environment(CONTAINERFILE, "ORBIT_STATE_DIR") not in mounts(edited)


def test_an_unset_variable_is_reported() -> None:
    with pytest.raises(AssertionError, match="ORBIT_STATE_DIR"):
        environment("FROM python:3.14-slim\n", "ORBIT_STATE_DIR")


def test_the_container_runs_as_the_hosts_user() -> None:
    assert re.search(r'^\s+user: "\$\{UID:-1000\}:\$\{GID:-1000\}"$', COMPOSE, re.M)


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


@pytest.mark.parametrize("pattern", ["**/.env", "**/orbit-config", "**/*.pem", ".git"])
def test_the_build_context_leaves_out_secrets(pattern: str) -> None:
    assert pattern in CONTAINERIGNORE.splitlines()


def test_the_build_context_has_one_ignore_file_podmans_own() -> None:
    assert not (ROOT / ".dockerignore").exists()


def test_compose_builds_the_image_from_the_containerfile() -> None:
    assert "      dockerfile: deploy/Containerfile\n" in COMPOSE


def test_the_smoke_script_builds_and_runs_with_podman() -> None:
    smoke = SMOKE.read_text()
    assert 'podman build -f deploy/Containerfile -t "$image" .' in smoke
    assert 'podman run --rm --entrypoint orbit "$1" --help' in smoke
    # But for the registry's name and the label podman-compose gives a service.
    assert not re.search(r"(?<!com\.)\bdocker\b(?!\.io)", smoke, re.I)


def test_the_deploy_readme_points_at_the_container_docs() -> None:
    assert "../docs/serving/container.md" in DEPLOY_README
    assert "../docs/serving/smoke-test.md" in DEPLOY_README
    assert "\n# Hosting in a container\n" in CONTAINER_DOC


WOLFI_BASE = "${CHAINGUARD_REGISTRY}/wolfi-base:latest"


def test_the_final_stage_builds_on_wolfi_from_the_chainguard_registry_argument() -> None:
    assert stages(CONTAINERFILE)[-1].base == WOLFI_BASE


def test_a_final_stage_on_a_fixed_base_is_caught() -> None:
    edited = CONTAINERFILE.replace(f"FROM {WOLFI_BASE}\n\n", "FROM python:3.14-slim\n\n")
    assert edited != CONTAINERFILE
    assert stages(edited)[-1].base == "python:3.14-slim"


def test_the_chainguard_registry_defaults_to_chainguards_own() -> None:
    assert global_argument(CONTAINERFILE, "CHAINGUARD_REGISTRY") == "cgr.dev/chainguard"


def test_a_chainguard_registry_argument_declared_inside_a_stage_is_caught() -> None:
    declared = "ARG CHAINGUARD_REGISTRY=cgr.dev/chainguard\n"
    edited = CONTAINERFILE.replace(declared, "").replace(
        f"FROM {WOLFI_BASE}\n\n", f"FROM {WOLFI_BASE}\n{declared}\n"
    )
    assert global_argument(edited, "CHAINGUARD_REGISTRY") is None


def test_a_containerfile_without_a_stage_has_its_arguments_global() -> None:
    assert global_argument("ARG CHAINGUARD_REGISTRY=mirror\n", "CHAINGUARD_REGISTRY") == "mirror"


@pytest.mark.parametrize(
    "path",
    [
        "deploy/Containerfile",
        "deploy/compose.yaml",
        "deploy/.env.example",
        "deploy/smoke.sh",
        "deploy/setup.sh",
        "deploy/README.md",
        "README.md",
        "docs/serving/container.md",
        "docs/serving/smoke-test.md",
        "docs/serving/index.md",
        "docs/development/web-frontend.md",
    ],
)
def test_no_base_image_argument_is_left(path: str) -> None:
    assert "BASE_IMAGE" not in (ROOT / path).read_text()


def test_the_own_image_concept_is_gone() -> None:
    assert not (SERVING / "own-image.md").exists()


SETUP = (ROOT / "deploy" / "setup.sh").read_text()


def runs_a_tool_in_orbit(text: str) -> bool:
    """Whether ``text`` runs ``claude`` or ``kiro-cli`` in the orbit service, with
    podman-compose's ``exec`` or ``run --entrypoint``."""
    return bool(
        re.search(r"\bexec\s+(?:-\S+\s+)*orbit\s+(?:claude|kiro-cli)\b", text)
        or re.search(r"--entrypoint\s+(?:claude|kiro-cli)\s+orbit\b", text)
    )


def deploy_texts() -> dict[str, str]:
    """The text of the root README, each doc under ``docs/serving/`` and each file in
    ``deploy/``, by its path."""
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


def test_setup_runs_neither_agent_cli_in_the_orbit_service() -> None:
    assert not runs_a_tool_in_orbit(SETUP)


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


def test_setup_checks_claudes_login_with_the_tools_image_and_orbits_claude_volume() -> None:
    check = SETUP[SETUP.index("claude_run=(") :]
    assert "tools_image=localhost/orbit-tools:latest" in SETUP
    assert '--entrypoint /opt/orbit-tools/bin/claude "$tools_image"' in check
    assert '-v "${project}_claude-login:/home/orbit/.claude"' in check
    assert 'podman run --rm "${claude_run[@]}" auth status' in check
    assert "podman run --rm -it ${claude_run[*]} auth login" in check


def test_no_deploy_file_or_serving_doc_runs_an_agent_cli_in_the_orbit_service() -> None:
    assert [path for path, text in deploy_texts().items() if runs_a_tool_in_orbit(text)] == []


def test_the_orbit_service_guard_scans_the_root_readme() -> None:
    assert deploy_texts()["README.md"] == (ROOT / "README.md").read_text()


TOOLS_IMAGE = "localhost/orbit-tools:latest"
LOGIN_DOCS = {"README.md": (ROOT / "README.md").read_text(), "container.md": CONTAINER_DOC}


def shell_commands(text: str) -> list[list[str]]:
    """The commands in ``text``'s ``sh`` blocks, each joined across backslash continuations and
    split as the shell would."""
    blocks = re.findall(r"^```sh\n(.*?)^```", text, re.M | re.S)
    return [
        shlex.split(line, comments=True)
        for block in blocks
        for line in block.replace("\\\n", " ").splitlines()
        if line.strip()
    ]


def tools_runs(text: str, tool: str) -> list[list[str]]:
    """The options, up to and including the image, of each ``podman run`` of the orbit-tools
    image's ``tool`` in ``text``'s shell blocks."""
    return [
        command[2 : command.index(TOOLS_IMAGE) + 1]
        for command in shell_commands(text)
        if command[:2] == ["podman", "run"]
        and TOOLS_IMAGE in command
        and f"/opt/orbit-tools/bin/{tool}" in command
    ]


def without_identity(options: list[str]) -> list[str]:
    """``options`` without ``--rm``, ``-it``, and ``--user`` and ``--userns`` with their values,
    which differ between setup.sh's command and the docs'."""
    return [
        option
        for previous, option in zip(["", *options], options, strict=False)
        if option not in {"--rm", "-it", "--user", "--userns"}
        and previous not in {"--user", "--userns"}
    ]


def volume_targets(options: list[str]) -> dict[str, str]:
    """The path each volume in ``options``' ``-v`` mounts is mounted at, by its name without the
    ``deploy_`` project prefix."""
    return {
        source.removeprefix("deploy_"): target
        for previous, mount in zip(["", *options], options, strict=False)
        if previous == "-v"
        for source, target in [mount.split(":")[:2]]
    }


SETUP_CLAUDE_OPTIONS = without_identity(shlex.split(CLAUDE_RUN.format(ids="1000:1000")))
"""setup.sh's options for the orbit-tools image's claude, apart from its user."""


@pytest.mark.parametrize("doc", LOGIN_DOCS)
def test_each_docs_claude_login_carries_setups_options(doc: str) -> None:
    runs = tools_runs(LOGIN_DOCS[doc], "claude")
    assert runs
    assert [without_identity(run) for run in runs] == [SETUP_CLAUDE_OPTIONS] * len(runs)


@pytest.mark.parametrize(
    ("written", "drifted"),
    [
        ("--tmpfs /home/orbit", "--tmpfs /tmp"),
        ("-e HOME=/home/orbit", "-e HOME=/root"),
        ("CLAUDE_CONFIG_DIR=/home/orbit/.claude", "CLAUDE_CONFIG_DIR=/home/orbit/claude"),
        ("deploy_claude-login:/home/orbit/.claude", "deploy_claude-login:/root/.claude"),
        (
            "--entrypoint /opt/orbit-tools/bin/claude",
            "--entrypoint claude /opt/orbit-tools/bin/claude",
        ),
    ],
)
def test_a_docs_claude_login_drifting_from_setups_options_is_caught(
    written: str, drifted: str
) -> None:
    runs = tools_runs(CONTAINER_DOC.replace(written, drifted), "claude")
    assert runs
    assert any(without_identity(run) != SETUP_CLAUDE_OPTIONS for run in runs)


def orbit_volume_targets() -> dict[str, str]:
    """The path the orbit service mounts each named volume at, by the volume's name."""
    return {short["source"]: short["target"] for short in SHORT_MOUNT.finditer(COMPOSE)}


def test_the_container_docs_kiro_login_mounts_its_volumes_where_the_orbit_service_does() -> None:
    runs = tools_runs(CONTAINER_DOC, "kiro-cli")
    expected = {name: orbit_volume_targets()[name] for name in ("kiro-login", "kiro-home")}
    assert runs
    assert [volume_targets(run) for run in runs] == [expected] * len(runs)


def test_a_kiro_login_mount_drifting_from_the_orbit_service_is_caught() -> None:
    drifted = CONTAINER_DOC.replace("deploy_kiro-home:/home/orbit/.kiro", "deploy_kiro-home:/kiro")
    runs = tools_runs(drifted, "kiro-cli")
    expected = orbit_volume_targets()["kiro-home"]
    assert runs
    assert any(volume_targets(run)["kiro-home"] != expected for run in runs)


def test_the_container_doc_no_longer_says_agents_run_in_the_orbit_container() -> None:
    assert "agents run inside the orbit container" not in " ".join(CONTAINER_DOC.lower().split())
    assert "Agents and checks run in habitats, not in the orbit container" in CONTAINER_DOC


def test_the_final_stage_copies_orbit_from_the_bundle_stage() -> None:
    assert "orbit-bundle" in stage_names(CONTAINERFILE)
    final = stages(CONTAINERFILE)[-1].body
    assert re.search(r"^COPY --from=orbit-bundle /opt/orbit /opt/orbit$", final, re.M)


def test_orbit_built_in_the_final_stage_is_caught() -> None:
    edited = CONTAINERFILE.replace("COPY --from=orbit-bundle /opt/orbit /opt/orbit\n", "")
    assert "COPY --from=orbit-bundle" not in stages(edited)[-1].body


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
    """The script each ``RUN`` in ``body`` writes in place of any file, made executable, by path."""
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


def test_a_launcher_that_lets_in_the_bases_python_variables_is_caught() -> None:
    edited = CONTAINERFILE.replace(" -I -m orbit", " -m orbit")
    assert edited != CONTAINERFILE
    assert launchers(stages(edited)[-1].body)["/usr/local/bin/orbit"] != ORBIT_LAUNCHER


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("printf '#!/bin/sh", "true '#!/bin/sh"),
        ("rm -f /usr/local/bin/orbit \\\n    && ", ""),
        ("chmod 755 /usr/local/bin/orbit", "chmod 644 /usr/local/bin/orbit"),
    ],
)
def test_a_missing_kept_or_unexecutable_launcher_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert "/usr/local/bin/orbit" not in launchers(stages(edited)[-1].body)


def test_a_symlink_from_the_venv_onto_path_is_caught() -> None:
    edited = f"{CONTAINERFILE}RUN ln -sf /opt/orbit/.venv/bin/orbit /usr/local/bin/orbit\n"
    assert links(stages(edited)[-1].body) == {"/usr/local/bin/orbit": "/opt/orbit/.venv/bin/orbit"}


REGISTRY_ARGUMENT = "${ORBIT_CHAINGUARD_REGISTRY:-cgr.dev/chainguard}"


def test_compose_passes_the_chainguard_registry_from_its_own_variable() -> None:
    assert build_argument(COMPOSE, "CHAINGUARD_REGISTRY") == REGISTRY_ARGUMENT
    assert build_argument(COMPOSE, "BASE_IMAGE") is None


def test_a_chainguard_registry_compose_doesnt_pass_is_caught() -> None:
    edited = COMPOSE.replace(f'        CHAINGUARD_REGISTRY: "{REGISTRY_ARGUMENT}"\n', "")
    assert build_argument(edited, "CHAINGUARD_REGISTRY") is None


def test_the_env_example_names_the_chainguard_registry_commented() -> None:
    assert "\n# ORBIT_CHAINGUARD_REGISTRY=cgr.dev/chainguard\n" in ENV_EXAMPLE


INSTRUCTION = re.compile(r"^(?P<keyword>[A-Z]+)\s+(?P<arguments>(?:.*\\\n)*.*)$", re.M)
PACKAGE_MANAGER = re.compile(r"\b(?:apt-get|apt|dnf|yum|apk)\b")


@dataclass(frozen=True)
class Instruction:
    """A Containerfile instruction's keyword and its arguments, continuation lines included."""

    keyword: str
    arguments: str


def instructions(body: str) -> list[Instruction]:
    """The instructions in the stage ``body``, in order, leaving out comments."""
    return [
        Instruction(found["keyword"], found["arguments"]) for found in INSTRUCTION.finditer(body)
    ]


def final_instructions(containerfile: str) -> list[Instruction]:
    """The instructions of the last stage of ``containerfile``."""
    return instructions(stages(containerfile)[-1].body)


def final_user(body: str) -> str:
    """The user the stage ``body`` ends as, or nothing when it sets none."""
    users = [step.arguments for step in instructions(body) if step.keyword == "USER"]
    return users[-1] if users else ""


def runs_package_manager(body: str) -> bool:
    """Whether a ``RUN`` in the stage ``body`` calls a package manager."""
    return any(
        step.keyword == "RUN" and PACKAGE_MANAGER.search(step.arguments)
        for step in instructions(body)
    )


def step_after(steps: list[Instruction], keyword: str, arguments: str) -> Instruction | None:
    """The instruction in ``steps`` right after the one with ``keyword`` and ``arguments``."""
    found = [
        following
        for step, following in itertools.pairwise(steps)
        if (step.keyword, step.arguments) == (keyword, arguments)
    ]
    return found[0] if found else None


def test_the_final_stage_ends_as_the_build_ids() -> None:
    assert final_user(stages(CONTAINERFILE)[-1].body) == "${UID}:${GID}"


def test_a_final_stage_ending_as_root_is_caught() -> None:
    edited = CONTAINERFILE.replace("USER ${UID}:${GID}\n", "USER root\n")
    assert final_user(stages(edited)[-1].body) == "root"


def test_a_stage_without_a_user_has_none() -> None:
    assert final_user("RUN true\n") == ""


def test_a_step_never_followed_has_nothing_after_it() -> None:
    assert step_after(final_instructions(CONTAINERFILE), "EXPOSE", "8080") is None


def test_the_final_stage_reuses_a_user_and_group_with_the_build_ids() -> None:
    final = stages(CONTAINERFILE)[-1].body
    assert 'getent passwd "${UID}"' in final
    assert 'getent group "${GID}"' in final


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
    """The instruction ``arguments`` on one line, with continuations joined and spaces collapsed."""
    return " ".join(arguments.replace("\\\n", " ").split())


def final_commands(containerfile: str) -> list[str]:
    """The commands of each ``RUN`` in ``containerfile``'s last stage, each on one line."""
    return [
        one_line(step.arguments)
        for step in final_instructions(containerfile)
        if step.keyword == "RUN"
    ]


def falls_back_to_creating(command: str) -> bool:
    """Whether ``command`` makes the group and the user only when getent finds no build id."""
    user = USER_FALLBACK.search(command)
    return (
        GROUP_FALLBACK.search(command) is not None
        and user is not None
        and "--home-dir /home/orbit" in user["options"]
    )


def directory_options(command: str) -> dict[str, dict[str, str]]:
    """The options of each ``install -d`` in ``command``, by the directory it makes."""
    return {
        path: dict(itertools.batched(found["options"].split(), 2, strict=True))
        for found in INSTALL_DIRECTORY.finditer(command)
        for path in found["paths"].split()
    }


def final_directory_options(containerfile: str) -> dict[str, dict[str, str]]:
    """The options of each ``install -d`` in ``containerfile``'s last stage, by directory."""
    return {
        path: options
        for command in final_commands(containerfile)
        for path, options in directory_options(command).items()
    }


def test_the_final_stage_makes_the_group_and_user_only_when_getent_finds_none() -> None:
    assert any(falls_back_to_creating(command) for command in final_commands(CONTAINERFILE))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (">/dev/null || groupadd", ">/dev/null; groupadd"),
        (">/dev/null || groupadd", ">/dev/null && groupadd"),
        ("        || useradd", "        ; useradd"),
        ("        || useradd", "        && useradd"),
        ("--home-dir /home/orbit ", ""),
    ],
)
def test_a_group_or_user_made_regardless_or_without_its_home_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert not any(falls_back_to_creating(command) for command in final_commands(edited))


def test_a_user_fallback_on_the_same_line_still_passes() -> None:
    edited = CONTAINERFILE.replace(">/dev/null \\\n        || useradd", ">/dev/null || useradd")
    assert edited != CONTAINERFILE
    assert any(falls_back_to_creating(command) for command in final_commands(edited))


def test_orbits_home_is_owned_by_the_build_ids() -> None:
    assert final_directory_options(CONTAINERFILE)["/home/orbit"] == BUILD_IDS


@pytest.mark.parametrize("directory", PRIVATE_DIRECTORIES)
def test_each_volume_directory_is_private_to_the_build_ids(directory: str) -> None:
    assert final_directory_options(CONTAINERFILE)[directory] == {"-m": "700", **BUILD_IDS}


def test_directories_owned_by_the_name_orbit_are_caught() -> None:
    edited = CONTAINERFILE.replace('-o "${UID}" -g "${GID}"', "-o orbit -g orbit")
    assert edited != CONTAINERFILE
    options = final_directory_options(edited)
    assert options["/home/orbit"] != BUILD_IDS
    assert all(options[path] != {"-m": "700", **BUILD_IDS} for path in PRIVATE_DIRECTORIES)


def test_git_trusts_no_directory_as_orbits_user_owns_the_projects_it_works_in() -> None:
    assert "safe.directory" not in CONTAINERFILE
    assert environment_value(CONTAINERFILE, "GIT_CONFIG_COUNT") is None


def test_the_containerfile_runs_no_git_config() -> None:
    assert "git config --system" not in CONTAINERFILE


def test_a_git_config_at_build_time_is_caught() -> None:
    edited = f"{CONTAINERFILE}RUN git config --system --add safe.directory /workspace\n"
    assert "git config --system" in stages(edited)[-1].body


def test_only_the_toolchain_tools_bootstrap_and_final_stages_run_a_package_manager() -> None:
    using = [stage.name for stage in stages(CONTAINERFILE) if runs_package_manager(stage.body)]
    assert using == ["toolchain", "orbit-tools", "bootstrap", ""]


APK_ADD = re.compile(r"^apk add --no-cache (?P<packages>[\w. -]+?) && install -d /usr/local/bin$")
BOOTSTRAP_PACKAGES = {"git", "ca-certificates", "shadow", "posix-libc-utils"}
"""What the bootstrap stage installs: git, CA certificates and the user tools the agent slice's
user step uses, shadow's useradd and posix-libc-utils' getent."""
FINAL_PACKAGES = {"git", "shadow", "posix-libc-utils", "ca-certificates"}
"""What the final stage installs: git, the user tools its user step uses, and CA certificates."""


def stage_runs(body: str) -> list[str]:
    """The commands of each ``RUN`` in the stage ``body``, each on one line."""
    return [one_line(step.arguments) for step in instructions(body) if step.keyword == "RUN"]


def apk_packages(body: str) -> set[str] | None:
    """The packages the stage ``body`` installs, if its one ``RUN`` calling a package manager is
    an ``apk add --no-cache`` that then makes ``/usr/local/bin``; none otherwise."""
    runs = [run for run in stage_runs(body) if PACKAGE_MANAGER.search(run)]
    found = APK_ADD.match(runs[0]) if len(runs) == 1 else None
    return set(found["packages"].split()) if found else None


def bootstrap_packages(containerfile: str) -> set[str] | None:
    """The packages ``containerfile``'s ``bootstrap`` stage installs, if its only ``RUN`` is
    its ``apk add``; none if it runs anything else, or nothing."""
    body = named_stage(containerfile, "bootstrap").body
    return apk_packages(body) if len(stage_runs(body)) == 1 else None


def test_the_bootstrap_stage_is_based_on_wolfi_from_the_chainguard_registry() -> None:
    assert named_stage(CONTAINERFILE, "bootstrap").base == WOLFI_BASE


def test_the_bootstrap_stage_installs_only_git_ca_certificates_and_the_user_tools() -> None:
    assert bootstrap_packages(CONTAINERFILE) == BOOTSTRAP_PACKAGES


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("shadow posix-libc-utils \\", "shadow posix-libc-utils curl \\"),
        ("RUN apk add --no-cache git ca-certificates", "RUN apk add git ca-certificates"),
        ("\n    && install -d /usr/local/bin\n\nFROM debian", "\n\nFROM debian"),
        (
            "install -d /usr/local/bin\n\nFROM debian",
            "install -d /usr/local/bin\nRUN rm -rf /tmp\n\nFROM debian",
        ),
    ],
)
def test_a_bootstrap_stage_installing_more_or_running_more_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert bootstrap_packages(edited) != BOOTSTRAP_PACKAGES


def test_the_final_stage_installs_only_git_the_user_tools_and_ca_certificates() -> None:
    assert apk_packages(stages(CONTAINERFILE)[-1].body) == FINAL_PACKAGES


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("posix-libc-utils ca-certificates \\", "posix-libc-utils ca-certificates nodejs \\"),
        ("git shadow posix-libc-utils ca-certificates", "git shadow ca-certificates"),
        (
            "ca-certificates \\\n    && install -d /usr/local/bin\n\n# Only",
            "ca-certificates\n\n# Only",
        ),
        ("CMD []\n", "CMD []\nRUN apk add --no-cache python-3.14\n"),
    ],
)
def test_a_final_stage_installing_more_or_less_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert apk_packages(stages(edited)[-1].body) != FINAL_PACKAGES


def test_the_containerfile_header_says_how_to_build_the_bootstrap_image() -> None:
    build = "podman build --target bootstrap -t localhost/orbit-bootstrap:latest deploy"
    assert build in CONTAINERFILE[: CONTAINERFILE.index("\nFROM ")]


@pytest.mark.parametrize(
    "line",
    [
        "RUN apt-get update && apt-get install -y git",
        "RUN dnf install -y git",
        "RUN yum install -y git",
        "RUN apk add git",
    ],
)
def test_a_package_manager_in_the_web_stage_is_caught(line: str) -> None:
    edited = CONTAINERFILE.replace(
        "FROM debian:bookworm-slim AS web\n", f"FROM debian:bookworm-slim AS web\n{line}\n"
    )
    assert runs_package_manager(named_stage(edited, "web").body)


TOOLS_BIN = "/opt/orbit-tools/bin"
TOOLS_INSTALL = re.compile(rf"install -D -m 755 -t {re.escape(TOOLS_BIN)} (?P<files>[^&;|]+)")
KIRO_BINARIES = {"kiro-cli", "kiro-cli-chat", "kiro-cli-term"}
FROM_SOURCE = re.compile(r"\bfrom=(?P<source>[^\s,]+)")
UV_IMAGE = re.compile(
    r"^COPY --from=ghcr\.io/astral-sh/uv:(?P<version>\S+) /uv (?P<target>\S+)$", re.M
)


def tool_install(containerfile: str, marker: str) -> str:
    """The ``orbit-tools`` stage's ``RUN`` that mentions ``marker``, on one line, or nothing."""
    runs = [
        one_line(step.arguments)
        for step in instructions(named_stage(containerfile, "orbit-tools").body)
        if step.keyword == "RUN"
    ]
    return next((run for run in runs if marker in run), "")


def installed_tools(install: str) -> set[str]:
    """The names of the files ``install`` puts in the ``orbit-tools`` stage's bin directory."""
    found = TOOLS_INSTALL.search(install)
    return (
        {posixpath.basename(path.strip('"')) for path in found["files"].split()} if found else set()
    )


def checks_before_unpacking(install: str) -> bool:
    """Whether ``install`` checks the archive's sha256 against Kiro's index before unpacking it."""
    checked, unpacked = install.find("sha256sum -c"), install.find("zipfile -e")
    return "/stable/index.json" in install and -1 < checked < unpacked


def checks_before_installing(install: str) -> bool:
    """Whether ``install`` checks Claude's binary against its release manifest before keeping it."""
    checked, installed = install.find("sha256sum -c"), install.find(f"-t {TOOLS_BIN}")
    return "/manifest.json" in install and -1 < checked < installed


def final_sources(containerfile: str) -> set[str]:
    """The stages and images ``containerfile``'s last stage copies or mounts anything from."""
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


def test_the_kiro_archive_is_checked_against_kiros_index_before_it_is_unpacked() -> None:
    assert checks_before_unpacking(tool_install(CONTAINERFILE, "kiro-cli"))


def test_claudes_binary_is_checked_against_its_release_manifest_before_it_is_kept() -> None:
    assert checks_before_installing(tool_install(CONTAINERFILE, "claude-code-releases"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("sha256sum -c", "cat"),
        ("/stable/index.json", "/stable/latest/manifest.json"),
    ],
)
def test_an_unchecked_kiro_archive_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert not checks_before_unpacking(tool_install(edited, "kiro-cli"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("sha256sum -c", "cat"),
        ("/manifest.json", "/checksums.txt"),
    ],
)
def test_an_unchecked_claude_binary_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert not checks_before_installing(tool_install(edited, "claude-code-releases"))


def test_a_tools_stage_without_the_tool_has_no_install() -> None:
    edited = "FROM python:3.14-slim AS orbit-tools\nRUN true\n"
    assert tool_install(edited, "kiro-cli") == ""
    assert installed_tools(tool_install(edited, "kiro-cli")) == set()


def test_the_toolchain_leaves_the_agent_clis_and_uv_to_the_tools_stage() -> None:
    steps = instructions(named_stage(CONTAINERFILE, "toolchain").body)
    used = " ".join(f"{step.keyword} {step.arguments}" for step in steps)
    assert "claude" not in used
    assert "kiro" not in used
    assert "COPY --from=ghcr.io/astral-sh/uv" not in used


CHROMIUM_DEPS = re.compile(r"\bplaywright@(?P<version>\S+) install-deps chromium\b")


def chromium_deps_versions(body: str) -> list[str]:
    """The Playwright versions whose ``install-deps chromium`` the stage ``body`` runs."""
    return [
        found["version"]
        for step in instructions(body)
        if step.keyword == "RUN"
        for found in CHROMIUM_DEPS.finditer(step.arguments)
    ]


def test_the_toolchain_installs_chromiums_libraries_from_the_playwright_the_web_app_pins() -> None:
    body = named_stage(CONTAINERFILE, "toolchain").body
    pinned = WEB_PACKAGE["devDependencies"]["@playwright/test"]
    assert chromium_deps_versions(body) == [pinned]


def test_chromiums_libraries_from_another_playwright_are_caught() -> None:
    pinned = WEB_PACKAGE["devDependencies"]["@playwright/test"]
    edited = CONTAINERFILE.replace(f"playwright@{pinned} ", "playwright@1.0.0 ")
    assert edited != CONTAINERFILE
    assert chromium_deps_versions(named_stage(edited, "toolchain").body) == ["1.0.0"]


def test_the_toolchain_cleans_apts_lists_and_npms_cache_with_chromiums_libraries() -> None:
    steps = instructions(named_stage(CONTAINERFILE, "toolchain").body)
    found = [step.arguments for step in steps if CHROMIUM_DEPS.search(step.arguments)]
    assert found
    assert "rm -rf /var/lib/apt/lists/* /root/.npm" in found[0]


@pytest.mark.parametrize("stage", ["toolchain", "orbit-tools"])
def test_a_habitats_stage_has_apt_fetch_over_https_before_its_first_update(stage: str) -> None:
    runs = stage_runs(named_stage(CONTAINERFILE, stage).body)
    updating = next(run for run in runs if "apt-get update" in run)
    before, _, _ = updating.partition("apt-get update")
    assert "s|http://deb.debian.org|https://deb.debian.org|g" in before


def test_the_toolchain_keeps_playwrights_browser_in_the_worktree() -> None:
    steps = instructions(named_stage(CONTAINERFILE, "toolchain").body)
    assert "PLAYWRIGHT_BROWSERS_PATH=0" in [
        step.arguments.strip() for step in steps if step.keyword == "ENV"
    ]


def test_the_toolchain_has_npx_and_as_many_test_workers_as_a_checks_memory_holds() -> None:
    body = named_stage(CONTAINERFILE, "toolchain").body
    assert any(run.endswith("npx-cli.js /usr/local/bin/npx") for run in stage_runs(body))
    assert "PYTEST_XDIST_AUTO_NUM_WORKERS=4" in [
        step.arguments.strip() for step in instructions(body) if step.keyword == "ENV"
    ]


def test_the_toolchain_runs_checks_on_the_python_uv_installs() -> None:
    body = named_stage(CONTAINERFILE, "toolchain").body
    settings = [step.arguments.strip() for step in instructions(body) if step.keyword == "ENV"]
    assert "UV_PYTHON_INSTALL_DIR=/opt/python" in settings
    assert "UV_PYTHON_PREFERENCE=only-managed" in settings
    assert any("uv python install 3.14" in run for run in stage_runs(body))


def test_the_toolchain_compiles_its_pythons_library_as_no_check_can_write_there() -> None:
    [install] = [
        run
        for run in stage_runs(named_stage(CONTAINERFILE, "toolchain").body)
        if "uv python install" in run
    ]
    assert "-m compileall -q /opt/python" in install
    assert "os.cpython-314.pyc" in install


def test_the_final_stage_takes_only_orbits_bundle_from_another_stage() -> None:
    assert final_sources(CONTAINERFILE) == {"orbit-bundle"}


@pytest.mark.parametrize(
    "line",
    [
        "RUN --mount=type=bind,from=orbit-tools,source=/opt/orbit-tools/bin,target=/tmp/t "
        "cp /tmp/t/claude /tmp/t/kiro-cli /tmp/t/uv /usr/local/bin/",
        "COPY --from=toolchain /usr/local/bin/node /usr/local/bin/node",
        "COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv",
    ],
)
def test_a_runtime_or_toolchain_in_the_final_stage_is_caught(line: str) -> None:
    assert final_sources(f"{CONTAINERFILE}{line}\n") != {"orbit-bundle"}


def test_the_bases_command_is_cleared_after_the_entrypoint() -> None:
    steps = final_instructions(CONTAINERFILE)
    entrypoint = '["orbit", "serve"]'
    assert step_after(steps, "ENTRYPOINT", entrypoint) == Instruction("CMD", "[]")


def test_a_kept_base_command_is_caught() -> None:
    edited = CONTAINERFILE.replace("CMD []\n", "")
    assert Instruction("CMD", "[]") not in final_instructions(edited)


def test_the_smoke_script_is_executable() -> None:
    assert SMOKE.is_file()
    assert os.access(SMOKE, os.X_OK)


def test_the_docs_document_the_smoke_script_and_the_registry_variable() -> None:
    assert "deploy/smoke.sh" in SMOKE_DOC
    assert "ORBIT_CHAINGUARD_REGISTRY" in CONTAINER_DOC
    assert "smoke.sh" in DEPLOY_README


UV_SYNC = re.compile(r"\buv\s+sync\b(?P<options>[^&;|]*)")
UV_PYTHON_INSTALL = re.compile(r"\buv\s+python\s+install\b(?P<versions>[^&;|]*)")
BUNDLE_SYNC = "RUN uv sync --frozen --no-dev --all-extras --no-editable --python 3.14"
DEPENDENCY_SYNC = "RUN uv sync --frozen --no-dev --all-extras --no-install-project --python 3.14"


def named_stage(containerfile: str, name: str) -> Stage:
    """The stage of ``containerfile`` called ``name``."""
    found = [stage for stage in stages(containerfile) if stage.name == name]
    assert found, f"the Containerfile has no stage {name}"
    return found[0]


def bundle_stage(containerfile: str) -> str:
    """The instructions of ``containerfile``'s ``orbit-bundle`` stage."""
    return named_stage(containerfile, "orbit-bundle").body


def run_commands(body: str) -> list[str]:
    """The commands of each ``RUN`` in the stage ``body``, continuation lines joined."""
    return [
        step.arguments.replace("\\\n", " ") for step in instructions(body) if step.keyword == "RUN"
    ]


def uv_syncs(body: str) -> list[str]:
    """The options of each ``uv sync`` the stage ``body`` runs, in order."""
    return [
        found["options"] for command in run_commands(body) for found in UV_SYNC.finditer(command)
    ]


def syncs_frozen_without_dev(body: str) -> bool:
    """Whether the stage ``body`` syncs, and every ``uv sync`` in it is frozen and skips dev."""
    syncs = uv_syncs(body)
    return bool(syncs) and all({"--frozen", "--no-dev"} <= set(sync.split()) for sync in syncs)


def asks_for_python(body: str, version: str) -> bool:
    """Whether the stage ``body`` syncs or installs with uv on Python ``version``."""
    wanted = re.compile(rf"(?:^|\s){re.escape(version)}(?:\s|$)")
    on_sync = any(
        re.search(rf"--python[=\s]+{re.escape(version)}(?:\s|$)", sync) for sync in uv_syncs(body)
    )
    installed = any(
        wanted.search(found["versions"])
        for command in run_commands(body)
        for found in UV_PYTHON_INSTALL.finditer(command)
    )
    return on_sync or installed


def is_under_orbit(path: str | None) -> bool:
    """Whether ``path`` lies inside ``/opt/orbit``, the only directory the final stage copies."""
    return path is not None and posixpath.normpath(path).startswith("/opt/orbit/")


@pytest.mark.parametrize("variable", ["UV_PYTHON_INSTALL_DIR", "UV_PROJECT_ENVIRONMENT"])
def test_the_bundle_keeps_orbits_python_and_venv_under_opt_orbit(variable: str) -> None:
    assert is_under_orbit(environment_value(bundle_stage(CONTAINERFILE), variable))


def test_the_bundle_uses_only_uvs_own_python() -> None:
    assert environment_value(bundle_stage(CONTAINERFILE), "UV_PYTHON_PREFERENCE") == "only-managed"


def test_the_bundle_syncs_frozen_without_dev_dependencies() -> None:
    assert syncs_frozen_without_dev(bundle_stage(CONTAINERFILE))


def test_the_bundle_asks_for_python_3_14() -> None:
    assert asks_for_python(bundle_stage(CONTAINERFILE), "3.14")


def test_every_bundle_sync_installs_orbits_extras_so_telemetry_can_be_turned_on() -> None:
    syncs = uv_syncs(bundle_stage(CONTAINERFILE))
    assert syncs
    assert all("--all-extras" in sync.split() for sync in syncs)


def test_a_bundle_sync_without_the_extras_is_caught() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace(BUNDLE_SYNC, BUNDLE_SYNC.replace(" --all-extras", ""))
    )
    assert not all("--all-extras" in sync.split() for sync in uv_syncs(edited))


def test_the_bundles_last_sync_installs_orbit_rather_than_linking_the_source() -> None:
    assert "--no-editable" in uv_syncs(bundle_stage(CONTAINERFILE))[-1].split()


def test_a_missing_python_install_dir_is_caught() -> None:
    edited = CONTAINERFILE.replace("    UV_PYTHON_INSTALL_DIR=/opt/orbit/python \\\n", "")
    assert not is_under_orbit(environment_value(bundle_stage(edited), "UV_PYTHON_INSTALL_DIR"))


def test_a_missing_managed_python_preference_is_caught() -> None:
    edited = CONTAINERFILE.replace("    UV_PYTHON_PREFERENCE=only-managed \\\n", "")
    assert environment_value(bundle_stage(edited), "UV_PYTHON_PREFERENCE") is None


def test_a_project_environment_outside_opt_orbit_is_caught() -> None:
    edited = CONTAINERFILE.replace(
        "UV_PROJECT_ENVIRONMENT=/opt/orbit/.venv", "UV_PROJECT_ENVIRONMENT=/opt/orbit/../venv"
    )
    assert not is_under_orbit(environment_value(bundle_stage(edited), "UV_PROJECT_ENVIRONMENT"))


def test_a_last_sync_split_over_lines_still_passes_the_checks() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace(BUNDLE_SYNC, "RUN uv sync --frozen --no-dev \\\n    --no-editable")
    )
    assert len(uv_syncs(edited)) == len(uv_syncs(bundle_stage(CONTAINERFILE)))
    assert asks_for_python(edited, "3.14")
    assert syncs_frozen_without_dev(edited)
    assert "--no-editable" in uv_syncs(edited)[-1].split()


def test_a_python_installed_before_the_sync_counts_as_asked_for() -> None:
    edited = bundle_stage(CONTAINERFILE.replace(" --python 3.14", ""))
    assert not any("--python" in sync for sync in uv_syncs(edited))
    assert asks_for_python(edited, "3.14")
    assert not asks_for_python(edited, "3.13")


@pytest.mark.parametrize(
    ("sync", "flag"),
    [(BUNDLE_SYNC, " --no-dev"), (BUNDLE_SYNC, " --frozen"), (DEPENDENCY_SYNC, " --no-dev")],
)
def test_a_single_sync_with_dev_dependencies_or_unfrozen_is_caught(sync: str, flag: str) -> None:
    assert sync in CONTAINERFILE
    edited = bundle_stage(CONTAINERFILE.replace(sync, sync.replace(flag, "")))
    assert not syncs_frozen_without_dev(edited)


def test_a_bundle_that_never_syncs_is_caught() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace(f"{DEPENDENCY_SYNC} && ", "RUN ").replace(
            f"{BUNDLE_SYNC} && ", "RUN "
        )
    )
    assert not uv_syncs(edited)
    assert not syncs_frozen_without_dev(edited)


def test_a_last_sync_without_no_editable_is_caught() -> None:
    edited = bundle_stage(CONTAINERFILE.replace(" --no-editable --python", " --python"))
    assert "--no-editable" not in uv_syncs(edited)[-1].split()


def test_a_bundle_without_a_python_version_is_caught() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace(" --python 3.14", "").replace(
            "uv python install 3.14", "uv python install"
        )
    )
    assert not asks_for_python(edited, "3.14")


def test_a_missing_stage_is_reported() -> None:
    with pytest.raises(AssertionError, match="orbit-bundle"):
        bundle_stage("FROM python:3.14-slim\n")


DEPENDENCY_FILES = {"pyproject.toml", "uv.lock"}
CHECKOUT_COPY = "COPY . /opt/orbit/src\n"
PYTHON_INSTALL = "RUN uv python install 3.14"


def context_sources(step: Instruction) -> list[str]:
    """The build-context paths the ``COPY`` ``step`` copies: none for another step or image."""
    words = step.arguments.split()
    from_elsewhere = any(word.startswith("--from") for word in words)
    return (
        []
        if step.keyword != "COPY" or from_elsewhere
        else [word for word in words[:-1] if not word.startswith("--")]
    )


def steps_before_checkout(body: str) -> list[Instruction]:
    """The instructions of the stage ``body`` before it copies the whole checkout."""
    steps = instructions(body)
    found = [index for index, step in enumerate(steps) if context_sources(step) == ["."]]
    assert found, "the stage doesn't copy the whole checkout"
    return steps[: found[0]]


def steps_before_first_copy(body: str) -> list[Instruction]:
    """The instructions of the stage ``body`` before it copies anything from the build context."""
    return list(itertools.takewhile(lambda step: not context_sources(step), instructions(body)))


def installs_python(steps: list[Instruction], version: str) -> bool:
    """Whether a ``RUN`` in ``steps`` installs Python ``version`` with uv."""
    wanted = re.compile(rf"(?:^|\s){re.escape(version)}(?:\s|$)")
    return any(
        wanted.search(found["versions"])
        for step in steps
        if step.keyword == "RUN"
        for found in UV_PYTHON_INSTALL.finditer(step.arguments)
    )


def syncs_without_the_project(steps: list[Instruction]) -> bool:
    """Whether a ``RUN`` in ``steps`` syncs the locked dependencies without installing orbit."""
    return any(
        "--no-install-project" in found["options"].split()
        for step in steps
        if step.keyword == "RUN"
        for found in UV_SYNC.finditer(step.arguments.replace("\\\n", " "))
    )


def copied_from_context(steps: list[Instruction]) -> set[str]:
    """The build-context paths the ``COPY`` instructions in ``steps`` copy."""
    return {source for step in steps for source in context_sources(step)}


def test_the_bundle_installs_python_before_copying_from_the_context() -> None:
    assert installs_python(steps_before_first_copy(bundle_stage(CONTAINERFILE)), "3.14")


def test_the_bundle_syncs_the_dependencies_without_orbit_before_copying_the_checkout() -> None:
    assert syncs_without_the_project(steps_before_checkout(bundle_stage(CONTAINERFILE)))


def test_the_bundle_copies_only_the_dependency_files_before_the_checkout() -> None:
    copied = copied_from_context(steps_before_checkout(bundle_stage(CONTAINERFILE)))
    assert copied <= DEPENDENCY_FILES


def test_a_checkout_copied_first_is_caught() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace(CHECKOUT_COPY, "").replace(
            PYTHON_INSTALL, CHECKOUT_COPY + PYTHON_INSTALL
        )
    )
    assert not installs_python(steps_before_first_copy(edited), "3.14")
    assert not syncs_without_the_project(steps_before_checkout(edited))


def test_source_copied_before_the_checkout_is_caught() -> None:
    edited = bundle_stage(
        CONTAINERFILE.replace("COPY pyproject.toml uv.lock ", "COPY pyproject.toml uv.lock src ")
    )
    assert not copied_from_context(steps_before_checkout(edited)) <= DEPENDENCY_FILES


def test_a_copy_from_another_image_is_not_from_the_context() -> None:
    step = Instruction("COPY", "--from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv")
    assert context_sources(step) == []


def test_a_copys_options_are_not_its_sources() -> None:
    step = Instruction("COPY", "--chown=1000:1000 pyproject.toml uv.lock /opt/orbit/src/")
    assert context_sources(step) == ["pyproject.toml", "uv.lock"]


def test_a_bundle_that_never_copies_the_checkout_is_reported() -> None:
    with pytest.raises(AssertionError, match="whole checkout"):
        steps_before_checkout(bundle_stage(CONTAINERFILE.replace(CHECKOUT_COPY, "")))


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
    """The arguments of each ``keyword`` instruction in ``containerfile``'s stage ``name``."""
    body = named_stage(containerfile, name).body
    return [step.arguments for step in instructions(body) if step.keyword == keyword]


def test_the_web_stages_come_before_the_final_stage_which_stays_the_default_target() -> None:
    names = [stage.name for stage in stages(CONTAINERFILE)]
    assert names[-3:] == ["web-assets", "web", ""]
    assert stages(CONTAINERFILE)[-1].base == WOLFI_BASE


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
    assert "ENV HOME=/home/orbit" in body
    assert falls_back_to_creating(one_line(stage_steps(CONTAINERFILE, "web", "RUN")[0]))


def test_the_web_stage_runs_orbit_web_on_every_address_with_the_built_assets() -> None:
    [entrypoint] = stage_steps(CONTAINERFILE, "web", "ENTRYPOINT")
    assert json.loads(entrypoint) == WEB_ENTRYPOINT
    assert stage_steps(CONTAINERFILE, "web", "EXPOSE") == ["8433"]


def test_the_build_context_leaves_out_the_web_apps_packages_and_builds() -> None:
    for entry in ("web/node_modules", "web/.e2e-dist", "web/test-results", "src/orbit/web/assets"):
        assert entry in CONTAINERIGNORE.splitlines()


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
"""A stand-in podman-compose, logging each call with the directory it ran in and what it was
given to write: the habitat builds with ``STANDIN_BUILD``'s status, the batch starts with
``STANDIN_START``'s or hangs for ``STANDIN_HANG`` seconds, ``orbit batch status`` says
``STANDIN_STATUS``, ``orbit batch delete`` ends with ``STANDIN_DELETE``'s status, and the
runner's containers labelled ``orbit.started-by`` are
``STANDIN_LEFTOVER``'s lines of an id and that label's value, listed only for the key-only filter
and format a real runner would answer."""


def word_smoke_status(state: BatchState, repo_state: RepoState, reason: str, phase: int) -> str:
    """What ``orbit batch status`` says of a smoke batch in ``state`` over /projects/orbit, its
    repository in ``repo_state`` for ``reason`` at ``phase``, in the CLI's own wording."""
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
"""What ``orbit batch status`` says of a smoke batch whose task landed."""


@dataclass(frozen=True)
class StackRun:
    """How ``deploy/smoke.sh stack`` ran: its ``status``, its ``output`` and ``errors``, the URLs
    it curled, the podman-compose calls it made, each after the directory it ran in, and what
    those calls were given to write."""

    status: int
    output: str
    errors: str
    curled: list[str]
    composed: list[str]
    written: str


def run_stack(tmp_path: Path, env_file: str | None, environment: dict[str, str]) -> StackRun:
    """How ``deploy/smoke.sh stack`` ran from a copy of ``deploy/`` beside ``env_file`` as its
    ``.env``, with stand-in podman, podman-compose and curl, ``orbit batch status`` saying the
    task landed, and ``environment`` added."""
    deploy = tmp_path / "repo" / "deploy"
    deploy.mkdir(parents=True)
    shutil.copy(SMOKE, deploy / "smoke.sh")
    if env_file is not None:
        (deploy / ".env").write_text(env_file)
    tools = tmp_path / "bin"
    tools.mkdir()
    logs = tmp_path / "logs"
    logs.mkdir()
    (tools / "podman").write_text(STANDIN_PODMAN)
    (tools / "podman-compose").write_text(STANDIN_COMPOSE)
    (tools / "curl").write_text(
        "#!/bin/sh\nfor arg; do last=$arg; done\n"
        f'echo "$last" >> {shlex.quote(str(logs / "curl.log"))}\n'
        'echo \'{"control_plane": "wss://orbit:7433/"}\'\n'
    )
    for tool in ("podman", "podman-compose", "curl"):
        (tools / tool).chmod(0o755)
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
"""The projects folder the stack runs below have, as deploy/.env would set it."""


def run_smoke_stack(tmp_path: Path, env_file: str | None, environment: dict[str, str]) -> str:
    """The URLs ``deploy/smoke.sh stack`` curls, run as :func:`run_stack` does, with a projects
    folder, asserting it passes."""
    ran = run_stack(tmp_path, env_file, {**SMOKE_PROJECTS, **environment})
    assert ran.status == 0, ran.errors
    return "".join(f"{url}\n" for url in ran.curled)


def test_the_smoke_stack_check_targets_the_web_port_deploy_env_sets(tmp_path: Path) -> None:
    calls = run_smoke_stack(tmp_path, "GRAFANA_PORT=3000\nORBIT_WEB_PORT=9433\n", {})
    assert calls.splitlines() == [
        "http://127.0.0.1:9433/healthz",
        "http://127.0.0.1:9433/config.json",
    ]


def test_the_smoke_stack_check_takes_the_last_web_port_deploy_env_sets(tmp_path: Path) -> None:
    calls = run_smoke_stack(tmp_path, "ORBIT_WEB_PORT=9433\nORBIT_WEB_PORT='9533'\n", {})
    assert "http://127.0.0.1:9533/healthz" in calls.splitlines()


def test_the_smoke_stack_check_prefers_the_environments_web_port(tmp_path: Path) -> None:
    calls = run_smoke_stack(tmp_path, "ORBIT_WEB_PORT=9433\n", {"ORBIT_WEB_PORT": "9633"})
    assert "http://127.0.0.1:9633/healthz" in calls.splitlines()


def test_the_smoke_stack_check_defaults_to_8433_without_a_web_port(tmp_path: Path) -> None:
    calls = run_smoke_stack(tmp_path, None, {})
    assert "http://127.0.0.1:8433/healthz" in calls.splitlines()


def test_the_smoke_stack_check_ignores_a_commented_web_port(tmp_path: Path) -> None:
    calls = run_smoke_stack(tmp_path, "# ORBIT_WEB_PORT=9433\n", {})
    assert "http://127.0.0.1:8433/healthz" in calls.splitlines()


@dataclass(frozen=True)
class SmokeRun:
    """What a run of ``deploy/smoke.sh`` did: its ``result`` and the podman ``calls`` it made."""

    result: subprocess.CompletedProcess[str]
    calls: list[str]


def run_smoke_image(tmp_path: Path, failing: str | None) -> SmokeRun:
    """The run of ``deploy/smoke.sh`` from a copy of ``deploy/``, with a stand-in podman that logs
    each call and exits 1 on the subcommand ``failing``, if any."""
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
"""Spike S1's override of the Podman image's containers.conf, turning isolation back on."""
CGROUP_MOVE = (
    "for p in $(cat /sys/fs/cgroup/cgroup.procs); "
    'do echo "$p" > /sys/fs/cgroup/init/cgroup.procs 2>/dev/null || true; done'
)
STORAGE_STEP_START = 'store="${ORBIT_RUNNER_STORAGE:-/var/lib/containers/storage}"'
FUSE_SETTINGS = (
    '[storage.options.overlay]\nmount_program = "/usr/bin/fuse-overlayfs"\n'
    'mountopt = "nodev,fsync=0"\n'
)
"""The overlay settings of the Podman image's storage.conf, which mount with fuse-overlayfs."""
NATIVE_SETTINGS = '[storage.options.overlay]\nmountopt = "nodev"\n'
NATIVE_MARK = ".orbit-native-overlay"
WRITTEN_FILE = re.compile(r"printf '(?P<text>[^']*)' > (?P<path>/etc/\S+)")


def runner_stage(containerfile: str) -> str:
    """The instructions of ``containerfile``'s ``orbit-runner`` stage."""
    return named_stage(containerfile, "orbit-runner").body


def written_files(body: str) -> dict[str, str]:
    """The text each ``RUN`` in the stage ``body`` writes with ``printf`` under ``/etc``, by
    path."""
    return {
        found["path"]: found["text"].replace("\\n", "\n")
        for run in stage_runs(body)
        for found in WRITTEN_FILE.finditer(run)
    }


def isolation_override(containerfile: str) -> dict[str, object]:
    """The settings the runner stage's containers.conf drop-in holds, or none when it writes
    none."""
    text = written_files(runner_stage(containerfile)).get(ISOLATED_CONF)
    return tomllib.loads(text) if text is not None else {}


def does_cgroup_step(script: str) -> bool:
    """Whether the entry ``script`` moves every process out of the cgroup's root, leaving alone
    one that's gone, then enables the cpu, memory and pids controllers, stopping on any error."""
    lines = script.splitlines()
    step = [
        "mkdir -p /sys/fs/cgroup/init",
        CGROUP_MOVE,
        'echo "+cpu +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control',
    ]
    return lines[:2] == ["#!/bin/sh", "set -eu"] and lines[-4:-1] == step


def rootless_check(script: str) -> str:
    """The entry ``script`` up to its cgroup step, ending with ``echo started`` in its place, so
    a test can run its check alone."""
    lines = script.splitlines()
    return "\n".join([*lines[: lines.index(STORAGE_STEP_START)], "echo started\n"])


def storage_step(script: str) -> str:
    """The entry ``script``'s choice of storage alone: from its first line to its cgroup step."""
    lines = script.splitlines()
    first, after = lines.index(STORAGE_STEP_START), lines.index("mkdir -p /sys/fs/cgroup/init")
    return "\n".join(["set -eu", *lines[first:after], ""])


def run_storage_step(tmp_path: Path, *, mounts: bool) -> str:
    """The storage settings left by the entry's storage step, run on the store ``tmp_path/store``
    with a ``mount`` that works or fails as ``mounts`` says."""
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
    """A run of the runner entry's check, reading ``uid_map`` as its own uid map."""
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


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('\\ncgroups="enabled"\\n', "\\n"),
        ('netns="bridge"', 'netns="host"'),
        ("/90-isolated.conf\n", "/90-other.conf\n"),
    ],
)
def test_a_missing_or_changed_isolation_setting_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert isolation_override(edited) != S1_ISOLATION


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


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("\\nset -eu\\n", "\\n"),
        ("2>/dev/null || true; done", "; done"),
        ("+cpu +memory +pids", "+cpu +pids"),
    ],
)
def test_an_entry_script_without_the_whole_cgroup_step_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert not does_cgroup_step(launchers(runner_stage(edited))[RUNNER_START])


def test_the_runner_stage_starts_with_its_entry_script_as_root_keeping_podmans_storage() -> None:
    [entrypoint] = stage_steps(CONTAINERFILE, "orbit-runner", "ENTRYPOINT")
    assert json.loads(entrypoint) == [RUNNER_START]
    assert stage_steps(CONTAINERFILE, "orbit-runner", "VOLUME") == ["/var/lib/containers"]
    assert stage_steps(CONTAINERFILE, "orbit-runner", "CMD") == ["[]"]
    assert final_user(runner_stage(CONTAINERFILE)) == ""


def test_the_containerfile_header_says_how_to_build_the_runner_image() -> None:
    build = (
        "podman build -f deploy/Containerfile --target orbit-runner"
        " -t localhost/orbit-runner:latest ."
    )
    assert build in CONTAINERFILE[: CONTAINERFILE.index("\nFROM ")]


PODMAN_REMOTE = "/usr/local/bin/podman-remote"
PINNED_SHA256 = re.compile(r"^ARG PODMAN_REMOTE_SHA256_(?P<arch>AMD64|ARM64)=[0-9a-f]{64}$", re.M)
CHECKSUM_CHECK = 'echo "${checksum} ${work}/${package}" | sha256sum -c -'
"""The podman-remote install's check of the download against this machine's pinned sha256, on
one line."""


def podman_remote_install(containerfile: str) -> str:
    """The ``toolchain`` stage's ``RUN`` that installs podman-remote, on one line, or nothing."""
    runs = stage_runs(named_stage(containerfile, "toolchain").body)
    return next((run for run in runs if PODMAN_REMOTE in run), "")


def checks_podman_remote_before_installing(install: str) -> bool:
    """Whether ``install`` downloads podman-remote's pinned release and checks it against the
    sha256 pinned for its architecture before installing it."""
    downloaded = install.find("releases/download/v${PODMAN_REMOTE_VERSION}/")
    checked, installed = install.find(CHECKSUM_CHECK), install.find(PODMAN_REMOTE)
    pinned = all(
        f'arch={arch.lower()}; checksum="${{PODMAN_REMOTE_SHA256_{arch}}}"' in install
        for arch in ("AMD64", "ARM64")
    )
    return pinned and -1 < downloaded < checked < installed


def test_the_toolchain_pins_podman_remote_at_the_runners_minor_version() -> None:
    body = named_stage(CONTAINERFILE, "toolchain").body
    version = re.search(r"^ARG PODMAN_REMOTE_VERSION=(\d+\.\d+)\.\d+$", body, re.M)
    assert version
    assert PODMAN_IMAGE.endswith(f":v{version[1]}")
    assert {found["arch"] for found in PINNED_SHA256.finditer(body)} == {"AMD64", "ARM64"}


def test_the_toolchain_checks_podman_remote_against_its_pinned_sha256_before_installing_it() -> (
    None
):
    assert checks_podman_remote_before_installing(podman_remote_install(CONTAINERFILE))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("| sha256sum -c -; \\\n    tar", "; \\\n    tar"),
        ('${PODMAN_REMOTE_SHA256_AMD64}" ;;', '$(cat /tmp/sum)" ;;'),
        ("/download/v${PODMAN_REMOTE_VERSION}/", "/latest/download/"),
        (
            'echo "${checksum}  ${work}',
            'echo "$(sha256sum "${work}/${package}" | cut -d\' \' -f1)  ${work}',
        ),
        (
            'AMD64}" ;; \\\n        aarch64) arch=arm64; checksum="${PODMAN_REMOTE_SHA256_ARM64}',
            'ARM64}" ;; \\\n        aarch64) arch=arm64; checksum="${PODMAN_REMOTE_SHA256_AMD64}',
        ),
    ],
)
def test_an_unpinned_or_unchecked_podman_remote_is_caught(old: str, new: str) -> None:
    edited = CONTAINERFILE.replace(old, new)
    assert edited != CONTAINERFILE
    assert not checks_podman_remote_before_installing(podman_remote_install(edited))


def test_a_toolchain_without_podman_remote_has_no_install() -> None:
    assert podman_remote_install("FROM python:3.14-slim AS toolchain\nRUN true\n") == ""


COMPOSE_SERVICES = yaml.safe_load(COMPOSE_FILE)["services"]
RUNNER = COMPOSE_SERVICES["runner"]
STATE = "/home/orbit/.local/state/orbit"
SHARED_VOLUMES = {
    f"{STATE}/checkouts": Mount("volume", "orbit-checkouts"),
    f"{STATE}/homes": Mount("volume", "orbit-homes"),
    f"{STATE}/mirrors": Mount("volume", "orbit-mirrors"),
    f"{STATE}/contracts": Mount("volume", "orbit-contracts"),
}
"""The directories orbit and the runner share, at the same paths in both."""
SOCKET = {"/run/orbit": Mount("volume", "runner-sock")}
AUTH_FILE = "/run/orbit-auth/auth.json"
"""Where the runner's Podman finds the registry logins compose mounts."""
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
    "/run/orbit-auth/auth.json",
]


def runner_mounts(compose: str) -> dict[str, Mount]:
    """Each mount of the runner service in ``compose``, by its target."""
    return mounts(service_text(compose, "runner"))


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
    assert runner_mounts(COMPOSE_FILE) == SHARED_VOLUMES | SOCKET | {
        "/var/lib/containers": Mount("volume", "runner-storage"),
        "${ORBIT_PROJECTS}": Mount("bind", "${ORBIT_PROJECTS}", read_only=True),
        AUTH_FILE: Mount("bind", "${ORBIT_REGISTRIES_AUTH:-/dev/null}", read_only=True),
    }


def test_the_runner_reads_registry_logins_from_the_env_files_path_else_nothing() -> None:
    assert runner_mounts(COMPOSE_FILE)[AUTH_FILE] == Mount(
        "bind", "${ORBIT_REGISTRIES_AUTH:-/dev/null}", read_only=True
    )
    assert RUNNER_COMMAND[-2:] == ["--auth-file", AUTH_FILE]
    assert AUTH_FILE not in mounts(COMPOSE)
    assert "# ORBIT_REGISTRIES_AUTH=" in ENV_EXAMPLE


def test_the_runner_shares_its_directories_and_socket_at_orbits_own_paths_and_nothing_else() -> (
    None
):
    shared = SHARED_VOLUMES | SOCKET
    runner = runner_mounts(COMPOSE_FILE)
    assert {target: mounts(COMPOSE)[target] for target in shared} == shared
    assert set(runner) & set(mounts(COMPOSE)) == {*shared, "${ORBIT_PROJECTS}"}
    assert not {mount.source for mount in runner.values()} & {
        "orbit-state",
        "./orbit-config",
        "claude-login",
        "kiro-login",
        "kiro-home",
        "~/.gitconfig",
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("${ORBIT_PROJECTS}:${ORBIT_PROJECTS}:ro\n", "${ORBIT_PROJECTS}:${ORBIT_PROJECTS}\n"),
        ("runner-storage:/var/lib/containers\n", "orbit-state:/home/orbit/.local/state/orbit\n"),
    ],
)
def test_a_writable_projects_folder_or_orbits_state_in_the_runner_is_caught(
    old: str, new: str
) -> None:
    runner = service_text(COMPOSE_FILE, "runner")
    edited = COMPOSE_FILE.replace(runner, runner.replace(old, new))
    assert edited != COMPOSE_FILE
    assert runner_mounts(edited) != runner_mounts(COMPOSE_FILE)


def test_the_runner_is_on_the_edge_network_with_orbit_whose_mcp_server_its_gateways_reach() -> None:
    assert RUNNER["networks"] == ["edge"]
    assert "edge" in COMPOSE_SERVICES["orbit"]["networks"]


def test_the_runner_is_bounded_by_env_settings_with_defaults_and_restarts() -> None:
    assert RUNNER["mem_limit"] == "${ORBIT_RUNNER_MEMORY:-8g}"
    assert RUNNER["pids_limit"] == "${ORBIT_RUNNER_PIDS:-4096}"
    assert RUNNER["restart"] == "unless-stopped"
    assert "# ORBIT_RUNNER_MEMORY=8g\n" in ENV_EXAMPLE


def test_the_runner_runs_under_an_init_that_reaps_the_processes_its_podman_leaves() -> None:
    assert RUNNER["init"] is True


def test_orbit_mounts_the_shared_directories_and_the_socket_and_depends_on_the_runner() -> None:
    assert SHARED_VOLUMES.items() <= mounts(COMPOSE).items()
    assert SOCKET.items() <= mounts(COMPOSE).items()
    assert COMPOSE_SERVICES["orbit"]["depends_on"] == ["runner"]


def test_every_volume_orbit_shares_with_the_runner_is_named_at_the_top() -> None:
    named = yaml.safe_load(COMPOSE_FILE)["volumes"]
    assert {mount.source for mount in (SHARED_VOLUMES | SOCKET).values()} <= set(named)
    assert "runner-storage" in named


def test_the_collector_runs_chainguards_image_with_the_stacks_config_named() -> None:
    collector = COMPOSE_SERVICES["otel-collector"]
    assert collector["image"] == "cgr.dev/chainguard/opentelemetry-collector-contrib:latest"
    assert collector["command"] == ["--config=/etc/otelcol-contrib/config.yaml"]
    assert mounts(service_text(COMPOSE_FILE, "otel-collector")) == {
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
    """A run of ``load-images.sh``: its exit status and output, and the podman and podman-compose
    commands it ran, in order."""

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
    """Run ``load-images.sh`` from a copy of ``deploy/`` with stand-ins for podman and
    podman-compose, those holding ``failing`` failing when it's given, and ``env`` as its
    ``.env`` when given. The runner's ``image inspect`` answers each image's id from ``before``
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
    """The ``bin`` directory under ``tmp_path`` holding the podman and podman-compose stand-ins
    and the tools ``load-images.sh`` and they use, made for the run."""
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
    """Write ``ids`` to ``path`` as the stand-in reads them: an image and its id on each line."""
    path.write_text("".join(f"{image} {image_id}\n" for image, image_id in ids.items()))


def test_the_load_images_script_is_executable_and_strict() -> None:
    assert os.access(LOAD_IMAGES, os.X_OK)
    assert "\nset -euo pipefail\n" in LOAD_IMAGES.read_text()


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
    assert run.commands.count("podman-compose exec -T runner podman load") == len(LOADED_IMAGES)


def load_builds(run: LoadRun) -> list[str]:
    """The ``podman build`` commands ``run`` ran, in order."""
    return [command for command in run.commands if command.startswith("podman build ")]


@pytest.mark.parametrize(
    ("env", "registry"),
    [
        (f"UID=1000\nORBIT_CHAINGUARD_REGISTRY={MIRROR}\n", MIRROR),
        (f"ORBIT_CHAINGUARD_REGISTRY={CHAINGUARD}\nORBIT_CHAINGUARD_REGISTRY={MIRROR}\n", MIRROR),
        ("UID=1000\n# ORBIT_CHAINGUARD_REGISTRY=cgr.dev/chainguard\n", CHAINGUARD),
        ("ORBIT_CHAINGUARD_REGISTRY=\n", CHAINGUARD),
        (None, CHAINGUARD),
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


def test_load_images_stops_when_a_load_fails(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="podman load")
    assert run.status != 0
    assert len([command for command in run.commands if command.endswith("podman load")]) == 1


OLD_IDS = {image: f"old-{index}" for index, image in enumerate(LOADED_IMAGES)}
NEW_IDS = {image: f"new-{index}" for index, image in enumerate(LOADED_IMAGES)}


def removals(run: LoadRun) -> list[str]:
    """The ``rmi`` commands ``run`` ran through the runner, in order."""
    return [command for command in run.commands if " podman rmi " in command]


def test_load_images_never_prunes_the_runners_images(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, before=OLD_IDS, after=NEW_IDS)
    assert run.status == 0, run.output
    assert not [command for command in run.commands if "prune" in command]


def test_load_images_removes_through_the_runner_the_images_the_loads_replaced(
    tmp_path: Path,
) -> None:
    run = run_load_images(tmp_path, before=OLD_IDS, after=NEW_IDS)
    assert run.status == 0, run.output
    assert removals(run) == [
        f"podman-compose exec -T runner podman rmi {image_id}" for image_id in OLD_IDS.values()
    ]
    last_load = max(
        index for index, command in enumerate(run.commands) if command.endswith("podman load")
    )
    assert run.commands.index(removals(run)[0]) > last_load


def test_load_images_asks_the_runner_for_each_images_id_before_and_after_the_loads(
    tmp_path: Path,
) -> None:
    run = run_load_images(tmp_path, before=OLD_IDS, after=NEW_IDS)
    inspects = [command for command in run.commands if "image inspect" in command]
    assert inspects == [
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


def test_load_images_removes_nothing_when_a_load_fails(tmp_path: Path) -> None:
    run = run_load_images(tmp_path, failing="podman load", before=OLD_IDS, after=NEW_IDS)
    assert run.status != 0
    assert removals(run) == []


HABITAT_DEV_SERVICES = yaml.safe_load(HABITAT_DEV)["services"]
TEST_PODMAN_VOLUMES = {
    "/run/podman-test": Mount("volume", "podman-test-sock"),
    "/var/lib/orbit-test": Mount("volume", "podman-test-scratch"),
}
"""The test Podman's socket and scratch, which the habitat-dev override shares with the runner."""
TEST_PODMAN_OPTIONS = [
    "--test-socket",
    "/run/podman-test/podman.sock",
    "--test-scratch",
    "/var/lib/orbit-test",
]


def test_the_habitat_dev_runner_repeats_the_base_command_and_adds_the_test_podman() -> None:
    assert HABITAT_DEV_SERVICES["runner"]["command"] == [*RUNNER_COMMAND, *TEST_PODMAN_OPTIONS]


def test_the_habitat_dev_runner_mounts_the_test_podmans_socket_and_scratch_alone() -> None:
    assert runner_mounts(HABITAT_DEV) == TEST_PODMAN_VOLUMES


def test_the_habitat_dev_override_gives_orbit_none_of_the_test_podman() -> None:
    assert "orbit" not in HABITAT_DEV_SERVICES
    assert "ORBIT_TEST_CONTAINER_HOST" not in HABITAT_DEV
    assert not {mount.source for mount in mounts(COMPOSE).values()} & {
        mount.source for mount in TEST_PODMAN_VOLUMES.values()
    }


def test_a_habitat_dev_runner_command_drifting_from_the_base_is_caught() -> None:
    edited = HABITAT_DEV.replace("      - localhost/orbit:latest\n", "      - localhost/x:1\n")
    assert edited != HABITAT_DEV
    assert yaml.safe_load(edited)["services"]["runner"]["command"] != [
        *RUNNER_COMMAND,
        *TEST_PODMAN_OPTIONS,
    ]


def read_test_podman_isolation(compose: str) -> dict[str, object]:
    """The settings the habitat-dev override's test Podman writes to its containers.conf
    drop-in, or none when it writes none."""
    script = yaml.safe_load(compose)["services"]["podman-test"]["command"][-1]
    found = {
        match["path"]: match["text"].replace("\\n", "\n") for match in WRITTEN_FILE.finditer(script)
    }
    text = found.get(ISOLATED_CONF)
    return tomllib.loads(text) if text is not None else {}


TEST_PODMAN_ISOLATION = {"containers": {**S1_ISOLATION["containers"], "netns": "none"}}
"""S1's override as the test Podman writes it: its containers on no network unless they ask for
one, so a check's container doesn't reach out past the allow-list by default."""


def test_the_test_podmans_containers_get_no_network_by_default() -> None:
    assert read_test_podman_isolation(HABITAT_DEV) == TEST_PODMAN_ISOLATION


@pytest.mark.parametrize(
    ("old", "new"), [('netns="none"', 'netns="bridge"'), ("/90-isolated.conf\n", "/90-x.conf\n")]
)
def test_a_test_podman_drop_in_back_on_a_network_is_caught(old: str, new: str) -> None:
    edited = HABITAT_DEV.replace(old, new)
    assert edited != HABITAT_DEV
    assert read_test_podman_isolation(edited) != TEST_PODMAN_ISOLATION


def test_the_test_podman_chooses_its_storage_as_the_runner_does() -> None:
    script = yaml.safe_load(HABITAT_DEV)["services"]["podman-test"]["command"][-1]
    step = storage_step(launchers(runner_stage(CONTAINERFILE))[RUNNER_START])

    assert step.removeprefix("set -eu\n") in script.replace("$$", "$")
    assert script.index(NATIVE_MARK) < script.index("podman system service")


def test_the_smoke_script_finds_services_by_the_label_compose_gives_them() -> None:
    smoke = SMOKE.read_text()
    # podman-compose labels a container's service as Docker Compose does; its own labels name
    # the project, version and config alone, as start-runner.sh and backup.sh rely on too.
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


def test_the_smoke_stack_check_passes_when_batch_status_says_the_task_is_done(
    tmp_path: Path,
) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_STATUS": LANDED_STATUS})
    assert ran.status == 0, ran.errors
    assert "PASS stack" in ran.output


@pytest.mark.parametrize(
    "status",
    [
        word_smoke_status("finished", "failed", "no plan", 0),
        word_smoke_status("running", "running", "", 3),
    ],
    ids=["failed-with-a-reason", "running-at-a-phase"],
)
def test_the_smoke_stack_check_fails_when_batch_status_says_the_task_didnt_land(
    tmp_path: Path, status: str
) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_STATUS": status})
    assert ran.status == 1
    assert "didn't land: orbit batch status" in ran.errors


def test_the_smoke_stack_check_keeps_the_batch_of_a_task_that_didnt_land(tmp_path: Path) -> None:
    status = word_smoke_status("finished", "failed", "no plan", 0)
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_STATUS": status})
    assert not [call for call in ran.composed if "batch delete" in call]
    assert re.search(r"until orbit batch delete smoke-\d+", ran.errors)


def test_the_smoke_stack_check_fails_when_its_batch_cant_be_deleted(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_DELETE": "1"})
    assert ran.status == 1
    assert re.search(r"couldn't delete the batch smoke-\d+", ran.errors)


def test_the_smoke_stack_check_stops_waiting_for_the_task_at_its_timeout(tmp_path: Path) -> None:
    ran = run_stack(
        tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_HANG": "20", "SMOKE_TASK_TIMEOUT": "1"}
    )
    assert ran.status == 1
    assert "didn't land within 1 seconds (SMOKE_TASK_TIMEOUT)" in ran.errors


def test_the_smoke_stack_check_refuses_a_timeout_that_isnt_whole_seconds(tmp_path: Path) -> None:
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "SMOKE_TASK_TIMEOUT": "30m"})
    assert ran.status == 1
    assert "SMOKE_TASK_TIMEOUT must be a whole number of seconds" in ran.errors
    assert not [call for call in ran.composed if "batch" in call]


def test_the_smoke_stack_task_waits_half_an_hour_by_default() -> None:
    assert "limit=${SMOKE_TASK_TIMEOUT:-1800}" in SMOKE.read_text()


def test_the_smoke_stack_check_fails_on_containers_left_in_the_runner(tmp_path: Path) -> None:
    leftover = "0123abcd serve-0123456789abcdef\n4567cdef chat-0123456789abcdef\n"
    ran = run_stack(tmp_path, None, {**SMOKE_PROJECTS, "STANDIN_LEFTOVER": leftover})
    assert ran.status == 1
    assert "left running in the runner: 0123abcd\n" in ran.errors


def test_the_smoke_stack_check_names_every_container_serve_left(tmp_path: Path) -> None:
    leftover = "0123abcd serve-0123456789abcdef\n89abcdef serve-fedcba9876543210\n"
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
