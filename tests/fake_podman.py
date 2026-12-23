"""Stand-in for the ``podman`` CLI, driven by a JSON scenario file.

Usage: python fake_podman.py SCENARIO.json SUBCOMMAND [args...]

The scenario maps a subcommand (``run``, ``exec``, ``rm``, ``ps``, and ``network`` and ``pod``
with their own subcommand, such as ``network ls`` or ``pod create``) to its answer,
``{"stdout": str, "stderr": str, "exit": int, "hang": bool}``, each part optional; a subcommand
the scenario leaves out prints nothing and exits 0, but ``pod ps``, which lists no pods. A
subcommand mapped to a list of answers gets them in turn, one a run, as its recorded calls
count them, and the last from then on.
``exec`` prints its stdin rather than ``stdout``, which only one not ``--interactive``, as a
listing of processes is, prints after it; with ``"hang": true``, an interactive one
(``--interactive``, as a command run is, rather than the ``exec`` that delivers a signal) reads
nothing and sleeps instead. With ``"local": true``, ``exec`` runs its command here, the host
standing in for the container: an interactive one starts in a session of its own after
``"delay"`` seconds, outliving this client as a server-side exec session does, and the client
exits as it does; any other runs to its end.
``build`` writes its answer's ``"iid"``, when given, to the ``--iidfile`` it's handed. An
``exec`` not run locally, once its stdin ends, appends ``{"argv": [...], "stdin": str}`` to
``SCENARIO.json.stdin``.
Unless the scenario answers them, ``images`` and ``rmi`` work on the images in
``SCENARIO.json.images``, a JSON list of ``podman images`` entries, none when it's absent:
``images`` prints them all, whatever its filters, and then drops those marked
``"GoesAfterListing": true``, as another removal might; ``rmi ID`` removes the one with that id,
exits 1 saying it's not known when there's none, or, for one marked ``"InUse": true`` or one
another image is built on, exits 2 as Podman does for an image in use or with a child. As
Podman does, unless given ``--no-prune``, ``rmi`` also removes the image the removed one was
built on, its ``"ParentId"``, when that image is untagged (has no ``"Names"``), unused and no
other image is built on it, and so on down.
Unless the scenario answers them, ``network ls``, ``network create`` and ``network rm`` work on
the networks in ``SCENARIO.json.networks``, and ``ps``, ``run``, ``network connect`` and
``network disconnect`` on the containers in ``SCENARIO.json.containers``, each a JSON list, when
that file exists: ``network ls`` prints them all, whatever its filters, ``ps`` those its
``--filter``s keep, as Podman's do: ``id=X`` keeps the containers whose id begins with ``X``,
``label=NAME`` those carrying the label ``NAME``, ``label=NAME=VALUE`` those carrying it with
``VALUE`` and ``network=NAME`` those on the network ``NAME``; ``network create`` adds the
network its ``--label``s, ``--subnet`` and name describe, and ``run`` adds a running container
labelled as it says, on its ``--network``s, in its ``--pod`` (its ``"Pod"``, empty without
one), and prints its id: its ``--name``, when given, or a
new 64-digit hexadecimal id. ``network rm NAME`` removes that network, exits 1 saying it's not
found when there's none, or exits 2 as Podman does when a stored container is on it;
``network connect NAME ID`` and ``network disconnect NAME ID`` add the network to the
container's ``Networks`` and take it away.
The scenario's ``"gates"`` maps a subcommand, named as above, to a path: the first run of it to
claim the gate, by creating that path with ``.claimed`` added, works out its answer, then gives
it only once the path exists, for ``GATE_TIMEOUT`` seconds at most; later runs answer at once.
Each run appends ``{"argv": [...], "env": {...}, "group": int, "live_groups": [...]}`` to
``SCENARIO.json.calls``, ``env`` holding the variables in ``RECORDED_ENV`` that are set,
``group`` this run's process group and ``live_groups`` the groups of earlier runs that still
have a process, and for a ``build`` also ``"dockerfile"``, the text of its ``--file``; a local
interactive ``exec`` appends it once its command is started, the others first.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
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
    """Whether process group ``group`` still has a process."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


def read_groups(calls_path: Path) -> set[int]:
    """The process groups of the runs recorded in ``calls_path``; none when there are none."""
    if not calls_path.exists():
        return set()
    return {json.loads(line)["group"] for line in calls_path.read_text().splitlines()}


def record_call(scenario_path: Path, extra: dict[str, object] | None = None) -> None:
    """Append this run's arguments, recorded variables and process group, the earlier runs'
    groups still live, and ``extra``, to the scenario's calls."""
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
    """The command an ``exec``'s ``arguments``, those after ``exec``, run: what follows the
    options and the container."""
    if arguments[0] == "--interactive":
        return find_command(arguments[1:])
    if arguments[0] in EXEC_OPTIONS_WITH_VALUES:
        return find_command(arguments[2:])
    return arguments[1:]


def run_locally(scenario_path: Path, answer: dict[str, object]) -> int:
    """Run the ``exec``'s command here, as the scenario's ``local`` answer says, and return its
    exit status."""
    command = find_command(sys.argv[3:])
    if "--interactive" not in sys.argv:
        record_call(scenario_path)
        return subprocess.run(command).returncode
    delayed = ["sh", "-c", DELAYED, str(answer.get("delay", 0)), *command]
    started = subprocess.Popen(delayed, start_new_session=True)
    record_call(scenario_path)
    return started.wait()


def answer_exec(scenario_path: Path, answer: dict[str, object]) -> None:
    """Print the stdin of an ``exec`` not run locally, having hung first if ``answer`` says so,
    and record it once it ends; then, for one not interactive, its answer's ``stdout``."""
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


def option_value(name: str) -> str | None:
    """The value given to the option ``name`` among this run's arguments, if it's given."""
    arguments = sys.argv[3:]
    return arguments[arguments.index(name) + 1] if name in arguments else None


def answer_build(scenario_path: Path, answer: dict[str, object]) -> None:
    """Record a ``build`` with the text of its Dockerfile, and write its answer's image id to
    its ``--iidfile``."""
    dockerfile = option_value("--file")
    text = Path(dockerfile).read_text() if dockerfile and Path(dockerfile).exists() else None
    record_call(scenario_path, {"dockerfile": text})
    image_id_file = option_value("--iidfile")
    if image_id_file and "iid" in answer:
        Path(image_id_file).write_text(str(answer["iid"]))


def read_images(scenario_path: Path) -> list[dict[str, Any]]:
    """The images in the scenario's store; none when it has none."""
    path = Path(f"{scenario_path}.images")
    return json.loads(path.read_text()) if path.exists() else []


def answer_images(scenario_path: Path) -> dict[str, Any]:
    """The answer to an ``images`` or ``rmi`` from the scenario's store, having removed the
    image an ``rmi`` names unless it's in use or built on."""
    images = read_images(scenario_path)
    if sys.argv[2] == "images":
        staying = [image for image in images if not image.get("GoesAfterListing")]
        Path(f"{scenario_path}.images").write_text(json.dumps(staying))
        return {"stdout": json.dumps(images)}
    return remove_image(scenario_path, images, sys.argv[-1], "--no-prune" not in sys.argv[3:])


def remove_image(
    scenario_path: Path, images: list[dict[str, Any]], image_id: str, prune: bool
) -> dict[str, Any]:
    """The answer to an ``rmi`` of ``image_id`` from the store holding ``images``, having
    removed it from the store unless it's in use or built on, and, when ``prune``, the untagged
    images it leaves without a child."""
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
    """The ids of the images removed from ``by_id`` from ``parent_id`` down, as Podman prunes
    them: each untagged, unused, and with no other image built on it."""
    parent = by_id.get(parent_id) if parent_id else None
    if parent is None or not is_prunable(by_id, parent):
        return []
    del by_id[parent["Id"]]
    return [parent["Id"], *prune_parents(by_id, parent.get("ParentId"))]


def is_held(by_id: dict[str, dict[str, Any]], image: dict[str, Any]) -> bool:
    """Whether Podman refuses to remove ``image`` from the store holding ``by_id`` besides: a
    container uses it, or an image there is built on it."""
    return bool(image.get("InUse")) or has_child(by_id, image["Id"])


def has_child(by_id: dict[str, dict[str, Any]], image_id: str) -> bool:
    """Whether an image in ``by_id`` is built on the image ``image_id``."""
    return any(other.get("ParentId") == image_id for other in by_id.values())


def is_prunable(by_id: dict[str, dict[str, Any]], image: dict[str, Any]) -> bool:
    """Whether Podman prunes ``image`` from the store holding ``by_id``: it's untagged, unused,
    and no image there is built on it."""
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
    """The values given to each of this run's options ``name``."""
    arguments = sys.argv[3:]
    return [arguments[index + 1] for index, argument in enumerate(arguments) if argument == name]


def read_labels() -> dict[str, str]:
    """The labels this run's ``--label`` options give."""
    pairs = (label.split("=", 1) for label in option_values("--label"))
    return {name: value for name, value in pairs}


def describe_created(named: str) -> dict[str, Any]:
    """The entry a ``network create`` or ``run`` adds to its store, as a listing prints it."""
    if named == "network create":
        return {
            "name": sys.argv[-1],
            "labels": read_labels(),
            "subnets": [{"subnet": option_value("--subnet")}],
        }
    return {
        "Id": option_value("--name") or f"{uuid.uuid4().hex}{uuid.uuid4().hex}",
        "Image": "",
        "Labels": read_labels(),
        "State": "running",
        "Networks": option_values("--network"),
        "Pod": option_value("--pod") or "",
    }


def is_kept(container: dict[str, Any], kept: str) -> bool:
    """Whether the ``--filter`` ``kept`` keeps ``container`` in a ``ps`` listing, as Podman's
    ``id``, ``label`` and ``network`` filters do; it keeps every container by any other
    filter."""
    kind, _, value = kept.partition("=")
    keeps = FILTERS.get(kind)
    return keeps is None or keeps(container, value)


def has_id(container: dict[str, Any], value: str) -> bool:
    """Whether ``container``'s id begins with ``value``, as Podman's ``id`` filter keeps it."""
    return str(container["Id"]).startswith(value)


def has_label(container: dict[str, Any], value: str) -> bool:
    """Whether ``container`` carries the label ``value`` names, ``NAME`` or ``NAME=VALUE``, as
    Podman's ``label`` filter keeps it."""
    name, has_value, wanted = value.partition("=")
    labels = container.get("Labels") or {}
    return name in labels and (not has_value or labels[name] == wanted)


def answer_store(store_path: Path, named: str) -> dict[str, Any]:
    """The answer to ``named`` from the store at ``store_path``, having added to it what a
    ``network create`` or ``run`` makes, or changed it as a ``network rm``, ``connect`` or
    ``disconnect`` does."""
    entries = json.loads(store_path.read_text())
    if named in NETWORK_CHANGES:
        return NETWORK_CHANGES[named](store_path, entries)
    return answer_listing_or_creation(store_path, named, entries)


def answer_listing_or_creation(
    store_path: Path, named: str, entries: list[dict[str, Any]]
) -> dict[str, Any]:
    """The answer to ``named``, a listing or a creation, from the store at ``store_path``
    holding ``entries``, having added to it what a ``network create`` or ``run`` makes."""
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
    """The answer to ``subcommand``: the scenario's, or, for an ``images`` or ``rmi`` it
    leaves out, or a networks' or containers' command it leaves out when that store exists,
    the store's."""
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
    """This run's answer among ``answers`` to ``named``: the one answer, or, of a list, the one
    after those the recorded runs of ``named`` took, the last once they're all taken."""
    if isinstance(answers, dict):
        return dict(answers)
    return dict(answers[min(count_runs(scenario_path, named), len(answers) - 1)])


def count_runs(scenario_path: Path, named: str) -> int:
    """How many recorded runs the scenario names ``named``."""
    calls_path = Path(f"{scenario_path}.calls")
    words = named.split()
    lines = calls_path.read_text().splitlines() if calls_path.exists() else []
    return sum(json.loads(line)["argv"][: len(words)] == words for line in lines)


DEFAULT_ANSWERS = {"pod ps": {"stdout": "[]"}}
"""The answers to the subcommands the scenario leaves out that don't print nothing."""


def remove_network(store_path: Path, networks: list[dict[str, Any]]) -> dict[str, Any]:
    """The answer to a ``network rm`` of the network this run names from the store at
    ``store_path`` holding ``networks``: exits 1 saying it's not found when it isn't there, or
    2, as Podman does, when a container in the containers' store beside it is on it; else
    removes it."""
    name = sys.argv[-1]
    refusal = refuse_network_removal(store_path, networks, name)
    if refusal is not None:
        return refusal
    store_path.write_text(json.dumps([network for network in networks if network["name"] != name]))
    return {"stdout": f"{name}\n"}


def refuse_network_removal(
    store_path: Path, networks: list[dict[str, Any]], name: str
) -> dict[str, Any] | None:
    """The answer refusing a ``network rm`` of ``name`` from the store at ``store_path``
    holding ``networks``, if it's refused: one it doesn't hold, or one a container in the
    containers' store beside it is on."""
    if not any(network["name"] == name for network in networks):
        return {"stderr": f"Error: unable to find network {name}: network not found", "exit": 1}
    if any(is_on(container, name) for container in read_containers(store_path)):
        return {
            "stderr": f"Error: {name} has associated containers: network is being used",
            "exit": 2,
        }
    return None


def read_containers(store_path: Path) -> list[dict[str, Any]]:
    """The containers in the containers' store beside the store at ``store_path``; none when
    there's none."""
    containers_path = store_path.with_suffix(".containers")
    return json.loads(containers_path.read_text()) if containers_path.exists() else []


def is_on(container: dict[str, Any], network: str) -> bool:
    """Whether ``container`` is on ``network``."""
    return network in (container.get("Networks") or [])


def change_networks(store_path: Path, containers: list[dict[str, Any]]) -> dict[str, Any]:
    """The answer to a ``network connect`` or ``disconnect`` from the store at ``store_path``
    holding ``containers``, having added the network this run names to the container it names,
    or taken it away."""
    action, network, container_id = sys.argv[3:6]
    changed = [
        move_network(container, action, network) if container["Id"] == container_id else container
        for container in containers
    ]
    store_path.write_text(json.dumps(changed))
    return {}


def move_network(container: dict[str, Any], action: str, network: str) -> dict[str, Any]:
    """``container`` with ``network`` added to its networks, for a ``connect`` ``action``, or
    taken away, for a ``disconnect``."""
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
    """The store ``named`` works on, if it works on one and that store exists."""
    store_path = Path(f"{scenario_path}.{STORES[named]}") if named in STORES else None
    return store_path if store_path is not None and store_path.exists() else None


def name_subcommand(subcommand: str) -> str:
    """The name the scenario gives this run's ``subcommand``: with its own subcommand after it
    for ``network`` and ``pod``."""
    return f"{subcommand} {sys.argv[3]}" if subcommand in ("network", "pod") else subcommand


def hold_at_gate(scenario_path: Path, named: str) -> None:
    """Wait until the scenario's gate for ``named`` opens, if it has one and this run is the
    first to claim it."""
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
