"""Stand-in for the ``podman`` CLI, run as ``python fake_podman.py SCENARIO.json SUBCOMMAND
[args...]``, the scenario mapping a subcommand, such as ``run`` or ``network ls``, to its answer,
``{"stdout", "stderr", "exit", "hang"}``, or to a list of answers taken in turn; an ``exec``
answer's ``stdout_hex`` follows its stdout as raw bytes, which needn't be UTF-8. A subcommand it
leaves out exits 0, or works on the images, networks or containers store beside the scenario when
that exists, as Podman would; each run appends its argv, recorded environment and process groups to
``SCENARIO.json.calls``, and the scenario's ``gates`` hold the first run of a subcommand until its
path exists."""

import json
import os
import sys
import time
from pathlib import Path

TYPE_CHECKING = False
"""A constant of this script's own, as importing ``typing`` for it, like the modules only some
subcommands use, would lengthen every run."""

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

RECORDED_ENV = ("PODMAN_USERNS", "CONTAINER_HOST", "REGISTRY_AUTH_FILE")


DELAYED = 'sleep "$0"; exec "$@"'
"""Starts the command after ``$0`` seconds, as a server-side exec session may."""

EXEC_OPTIONS_WITH_VALUES = ("--workdir", "--env")

GATE_TIMEOUT = 30.0
"""How long, in seconds, a run held at a gate waits for it to open."""

GATE_POLL = 0.01
"""How often, in seconds, a run held at a gate looks whether it's open."""


def is_group_live(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


def read_groups(calls_path: Path) -> set[int]:
    if not calls_path.exists():
        return set()
    return {json.loads(line)["group"] for line in calls_path.read_text().splitlines()}


def record_call(scenario_path: Path, extra: dict[str, object] | None = None) -> None:
    calls_path = Path(f"{scenario_path}.calls")
    env = {name: os.environ[name] for name in RECORDED_ENV if name in os.environ}
    record = {
        "argv": sys.argv[2:],
        "env": env,
        "group": os.getpgrp(),
        "live_groups": sorted(filter(is_group_live, read_groups(calls_path))),
        **(extra or {}),
    }
    with open(calls_path, "a") as calls:
        calls.write(json.dumps(record) + "\n")


def find_command(arguments: list[str]) -> list[str]:
    if arguments[0] == "--interactive":
        return find_command(arguments[1:])
    if arguments[0] in EXEC_OPTIONS_WITH_VALUES:
        return find_command(arguments[2:])
    return arguments[1:]


def run_locally(scenario_path: Path, answer: dict[str, object]) -> int:
    import subprocess

    command = find_command(sys.argv[3:])
    if "--interactive" not in sys.argv:
        record_call(scenario_path)
        return subprocess.run(command).returncode
    delayed = ["sh", "-c", DELAYED, str(answer.get("delay", 0)), *command]
    started = subprocess.Popen(delayed, start_new_session=True)
    record_call(scenario_path)
    return started.wait()


def answer_exec(scenario_path: Path, answer: dict[str, object]) -> None:
    if "--interactive" in sys.argv and answer.get("hang"):
        time.sleep(60)
    received = bytearray()
    while chunk := os.read(sys.stdin.fileno(), 65536):
        sys.stdout.buffer.write(chunk)
        received += chunk
    record = {"argv": sys.argv[2:], "stdin": received.decode(errors="replace")}
    with open(f"{scenario_path}.stdin", "a") as stdins:
        stdins.write(json.dumps(record) + "\n")
    if "--interactive" not in sys.argv:
        sys.stdout.write(str(answer.get("stdout", "")))
        sys.stdout.flush()
        sys.stdout.buffer.write(bytes.fromhex(str(answer.get("stdout_hex", ""))))


def option_value(name: str) -> str | None:
    arguments = sys.argv[3:]
    return arguments[arguments.index(name) + 1] if name in arguments else None


def answer_build(scenario_path: Path, answer: dict[str, object]) -> None:
    dockerfile = option_value("--file")
    text = Path(dockerfile).read_text() if dockerfile and Path(dockerfile).exists() else None
    record_call(scenario_path, {"dockerfile": text})
    image_id_file = option_value("--iidfile")
    if image_id_file and "iid" in answer:
        Path(image_id_file).write_text(str(answer["iid"]))


def read_images(scenario_path: Path) -> list[dict[str, Any]]:
    path = Path(f"{scenario_path}.images")
    return json.loads(path.read_text()) if path.exists() else []


def answer_images(scenario_path: Path) -> dict[str, Any]:
    images = read_images(scenario_path)
    if sys.argv[2] == "images":
        staying = [image for image in images if not image.get("GoesAfterListing")]
        Path(f"{scenario_path}.images").write_text(json.dumps(staying))
        return {"stdout": json.dumps(images)}
    return remove_image(scenario_path, images, sys.argv[-1], "--no-prune" not in sys.argv[3:])


def remove_image(
    scenario_path: Path, images: list[dict[str, Any]], image_id: str, prune: bool
) -> dict[str, Any]:
    by_id = {image["Id"]: image for image in images}
    named = by_id.pop(image_id, None)
    if named is None:
        return {"stderr": f"Error: {image_id}: image not known", "exit": 1}
    if is_held(by_id, named):
        return {"stderr": f"image {image_id} is in use by a container or another image", "exit": 2}
    removed = [image_id, *(prune_parents(by_id, named.get("ParentId")) if prune else [])]
    Path(f"{scenario_path}.images").write_text(json.dumps(list(by_id.values())))
    return {"stdout": "".join(f"Deleted: {removed_id}\n" for removed_id in removed)}


def prune_parents(by_id: dict[str, dict[str, Any]], parent_id: str | None) -> list[str]:
    parent = by_id.get(parent_id) if parent_id else None
    if parent is None or not is_prunable(by_id, parent):
        return []
    del by_id[parent["Id"]]
    return [parent["Id"], *prune_parents(by_id, parent.get("ParentId"))]


def is_held(by_id: dict[str, dict[str, Any]], image: dict[str, Any]) -> bool:
    return bool(image.get("InUse")) or has_child(by_id, image["Id"])


def has_child(by_id: dict[str, dict[str, Any]], image_id: str) -> bool:
    return any(other.get("ParentId") == image_id for other in by_id.values())


def is_prunable(by_id: dict[str, dict[str, Any]], image: dict[str, Any]) -> bool:
    return not (image.get("Names") or image.get("InUse") or has_child(by_id, image["Id"]))


STORES = {
    "network ls": "networks",
    "network create": "networks",
    "network rm": "networks",
    "network connect": "containers",
    "network disconnect": "containers",
    "ps": "containers",
    "run": "containers",
}


def option_values(name: str) -> list[str]:
    arguments = sys.argv[3:]
    return [arguments[index + 1] for index, argument in enumerate(arguments) if argument == name]


def read_labels() -> dict[str, str]:
    pairs = (label.split("=", 1) for label in option_values("--label"))
    return {name: value for name, value in pairs}


def make_id() -> str:
    import uuid

    return f"{uuid.uuid4().hex}{uuid.uuid4().hex}"


def describe_created(named: str) -> dict[str, Any]:
    if named == "network create":
        return {
            "name": sys.argv[-1],
            "labels": read_labels(),
            "subnets": [{"subnet": option_value("--subnet")}],
        }
    return {
        "Id": option_value("--name") or make_id(),
        "Image": "",
        "Labels": read_labels(),
        "State": "running",
        "Networks": option_values("--network"),
        "Pod": option_value("--pod") or "",
    }


def is_kept(container: dict[str, Any], kept: str) -> bool:
    kind, _, value = kept.partition("=")
    keeps = FILTERS.get(kind)
    return keeps is None or keeps(container, value)


def has_id(container: dict[str, Any], value: str) -> bool:
    return str(container["Id"]).startswith(value)


def has_label(container: dict[str, Any], value: str) -> bool:
    name, has_value, wanted = value.partition("=")
    labels = container.get("Labels") or {}
    return name in labels and (not has_value or labels[name] == wanted)


def answer_store(store_path: Path, named: str) -> dict[str, Any]:
    entries = json.loads(store_path.read_text())
    if named in NETWORK_CHANGES:
        return NETWORK_CHANGES[named](store_path, entries)
    return answer_listing_or_creation(store_path, named, entries)


def answer_listing_or_creation(
    store_path: Path, named: str, entries: list[dict[str, Any]]
) -> dict[str, Any]:
    if named == "network ls":
        return {"stdout": json.dumps(entries)}
    if named == "ps":
        filters = option_values("--filter")
        listed = [entry for entry in entries if all(is_kept(entry, kept) for kept in filters)]
        return {"stdout": json.dumps(listed)}
    created = describe_created(named)
    store_path.write_text(json.dumps([*entries, created]))
    return {"stdout": f"{created.get('Id', '')}\n"}


def find_answer(scenario_path: Path, subcommand: str) -> dict[str, Any]:
    scenario = json.loads(scenario_path.read_text())
    if subcommand in ("images", "rmi") and subcommand not in scenario:
        return answer_images(scenario_path)
    named = name_subcommand(subcommand)
    store_path = find_store(scenario_path, named)
    if named not in scenario and store_path is not None:
        return answer_store(store_path, named)
    return take_turn(scenario_path, named, scenario.get(named, DEFAULT_ANSWERS.get(named, {})))


def take_turn(
    scenario_path: Path, named: str, answers: dict[str, Any] | list[dict[str, Any]]
) -> dict[str, Any]:
    if isinstance(answers, dict):
        return dict(answers)
    return dict(answers[min(count_runs(scenario_path, named), len(answers) - 1)])


def count_runs(scenario_path: Path, named: str) -> int:
    calls_path = Path(f"{scenario_path}.calls")
    words = named.split()
    lines = calls_path.read_text().splitlines() if calls_path.exists() else []
    return sum(json.loads(line)["argv"][: len(words)] == words for line in lines)


DEFAULT_ANSWERS = {"pod ps": {"stdout": "[]"}}
"""The answers to the subcommands the scenario leaves out that don't print nothing."""


def remove_network(store_path: Path, networks: list[dict[str, Any]]) -> dict[str, Any]:
    name = sys.argv[-1]
    refusal = refuse_network_removal(store_path, networks, name)
    if refusal is not None:
        return refusal
    store_path.write_text(json.dumps([network for network in networks if network["name"] != name]))
    return {"stdout": f"{name}\n"}


def refuse_network_removal(
    store_path: Path, networks: list[dict[str, Any]], name: str
) -> dict[str, Any] | None:
    if not any(network["name"] == name for network in networks):
        return {"stderr": f"Error: unable to find network {name}: network not found", "exit": 1}
    if any(is_on(container, name) for container in read_containers(store_path)):
        return {
            "stderr": f"Error: {name} has associated containers: network is being used",
            "exit": 2,
        }
    return None


def read_containers(store_path: Path) -> list[dict[str, Any]]:
    containers_path = store_path.with_suffix(".containers")
    return json.loads(containers_path.read_text()) if containers_path.exists() else []


def is_on(container: dict[str, Any], network: str) -> bool:
    return network in (container.get("Networks") or [])


def change_networks(store_path: Path, containers: list[dict[str, Any]]) -> dict[str, Any]:
    action, network, container_id = sys.argv[3:6]
    changed = [
        move_network(container, action, network) if container["Id"] == container_id else container
        for container in containers
    ]
    store_path.write_text(json.dumps(changed))
    return {}


def move_network(container: dict[str, Any], action: str, network: str) -> dict[str, Any]:
    others = [name for name in container.get("Networks") or [] if name != network]
    return {**container, "Networks": [*others, *([network] if action == "connect" else [])]}


FILTERS: dict[str, Callable[[dict[str, Any], str], bool]] = {
    "id": has_id,
    "label": has_label,
    "network": is_on,
}
"""What each ``ps`` filter kind keeps a container by, given the filter's value."""


NETWORK_CHANGES = {
    "network rm": remove_network,
    "network connect": change_networks,
    "network disconnect": change_networks,
}


def find_store(scenario_path: Path, named: str) -> Path | None:
    store_path = Path(f"{scenario_path}.{STORES[named]}") if named in STORES else None
    return store_path if store_path is not None and store_path.exists() else None


def name_subcommand(subcommand: str) -> str:
    return f"{subcommand} {sys.argv[3]}" if subcommand in ("network", "pod") else subcommand


def hold_at_gate(scenario_path: Path, named: str) -> None:
    gates = json.loads(scenario_path.read_text()).get("gates", {})
    if named not in gates:
        return
    gate = Path(gates[named])
    try:
        Path(f"{gate}.claimed").touch(exist_ok=False)
    except FileExistsError:
        return
    deadline = time.monotonic() + GATE_TIMEOUT
    while not gate.exists() and time.monotonic() < deadline:
        time.sleep(GATE_POLL)


def main() -> int:
    scenario_path = Path(sys.argv[1])
    subcommand = sys.argv[2]
    answer = find_answer(scenario_path, subcommand)
    if subcommand == "exec" and answer.get("local"):
        return run_locally(scenario_path, answer)
    if subcommand == "build":
        answer_build(scenario_path, answer)
    else:
        record_call(scenario_path)
    hold_at_gate(scenario_path, name_subcommand(subcommand))
    if subcommand == "exec":
        answer_exec(scenario_path, answer)
    else:
        sys.stdout.write(answer.get("stdout", ""))
    sys.stdout.flush()
    sys.stderr.write(answer.get("stderr", ""))
    return int(answer.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
