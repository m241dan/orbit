"""Stand-in for an ACP agent, replaying a captured transcript, driven by a JSON scenario file.

Usage: python fake_acp.py SCENARIO.json [args...]

The scenario is ``{"transcript": str, "messages": [...], "agents_dir": str, "ignore_cancel": bool,
"exit_at": int, "exit": int, "stderr": str}``, each optional. Its transcript is the lines of the
fixture ``transcript`` names in ``tests/fixtures/kiro/acp/``, then ``messages``, each
``{"direction": "in" | "out", "message": {...}}``.

Each JSON-RPC message the client sends on stdin must match the transcript's next ``in`` line: the
same ``method``, or for a reply to the agent's request, a response too. On a mismatch it writes
both messages to stderr and exits 99. After each match it writes the ``out`` lines up to the next
``in``, giving a recorded response the id the client used for its request; a recorded request of
the agent's is written as it is, and its reply is the next ``in``. With ``ignore_cancel`` a
``session/cancel`` is taken without a word. On reaching line ``exit_at``, or once the transcript
is done and stdin closes or SIGTERM comes, it writes ``stderr`` and exits with ``exit``.

Each run records ``{"argv", "pid", "cwd", "env", "tags", "received", "configs"}`` in a file of
its own, ``SCENARIO.json.calls.<start>-<pid>``, replacing it whole as messages arrive, so runs that
overlap keep their own records: ``tags`` are the process tags it carries, ``received`` is every
message the client sent, and ``configs`` the agent configs in ``agents_dir`` that ``session/new``
or ``session/set_mode`` named, as they were then. ``<start>`` is the run's monotonic start time,
zero-padded, so ``read_calls`` gives the records in start order. A SIGTERM adds
``terminated_at``, the ``time.monotonic()`` it came at, before the run finishes.
"""

import json
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import Any, NoReturn

FIXTURES = Path(__file__).parent / "fixtures" / "kiro" / "acp"
RECORDED_ENV = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_LOGS_HEADERS",
    "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
    "ORBIT_TEST_KEPT",
    "ORBIT_SECRET_TEST",
)
MISMATCH = 99


@dataclass
class Run:
    """This run's scenario, where its call is recorded, and what it has received so far.

    ``scenario_path`` is the scenario file, ``scenario`` its contents, and ``record_path`` the
    file this run's call is recorded in."""

    scenario_path: Path
    scenario: dict[str, Any]
    record_path: Path
    record: dict[str, Any] = field(default_factory=dict)
    ids: dict[Any, Any] = field(default_factory=dict)


def load_transcript(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    """The scenario's transcript lines: its fixture's, then its own."""
    name = scenario.get("transcript")
    text = (FIXTURES / name).read_text() if name else ""
    replayed = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [*replayed, *scenario.get("messages", [])]


def record_path(scenario_path: Path, start_ns: int, pid: int) -> Path:
    """The file the run started at ``start_ns`` with ``pid`` records its call in."""
    return scenario_path.with_name(f"{scenario_path.name}.calls.{start_ns:020d}-{pid}")


def read_calls(scenario_path: Path) -> list[dict[str, Any]]:
    """The calls the runs of ``scenario_path`` have recorded, in the order they started."""
    paths = sorted(scenario_path.parent.glob(f"{scenario_path.name}.calls.*"))
    return [json.loads(path.read_text()) for path in paths]


def save_record(run: Run) -> None:
    """Replace this run's record file with its record as it is now."""
    staged = run.record_path.with_name(f".{run.record_path.name}.tmp")
    staged.write_text(json.dumps(run.record) + "\n")
    os.replace(staged, run.record_path)


def named_config(message: dict[str, Any]) -> str | None:
    """The agent config a ``session/new`` or ``session/set_mode`` names, if it names one."""
    params = message.get("params") or {}
    names = {
        "session/new": (params.get("_meta") or {}).get("kiro", {}).get("modeId"),
        "session/set_mode": params.get("modeId"),
    }
    name = names.get(str(message.get("method")))
    return name if isinstance(name, str) else None


def note_received(run: Run, message: dict[str, Any]) -> None:
    """Add ``message`` to the record, with the config it names, and save it."""
    run.record["received"].append(message)
    name = named_config(message)
    agents_dir = run.scenario.get("agents_dir")
    path = Path(agents_dir) / f"{name}.json" if name and agents_dir else None
    if path is not None and path.exists():
        run.record["configs"][name] = json.loads(path.read_text())
    save_record(run)


def finish(run: Run) -> NoReturn:
    """Write the scenario's stderr and exit with its code."""
    sys.stderr.write(run.scenario.get("stderr", ""))
    sys.stderr.flush()
    sys.exit(int(run.scenario.get("exit", 0)))


def is_matching(expected: dict[str, Any], received: dict[str, Any]) -> bool:
    """Whether ``received`` is the message ``expected`` stands for: the same method, or both
    responses."""
    return expected.get("method") == received.get("method")


def write_out(run: Run, message: dict[str, Any]) -> None:
    """Write the agent's ``message``, a response carrying the id the client used."""
    is_response = "method" not in message and "id" in message
    sent = {**message, "id": run.ids.get(message["id"], message["id"])} if is_response else message
    sys.stdout.write(json.dumps(sent) + "\n")
    sys.stdout.flush()


def read_message(run: Run) -> dict[str, Any]:
    """The client's next message, noted in the record; finishes when stdin closes."""
    line = sys.stdin.readline()
    if not line:
        finish(run)
    if not line.strip():
        return read_message(run)
    message: dict[str, Any] = json.loads(line)
    note_received(run, message)
    return message


def is_ignored(run: Run, message: dict[str, Any]) -> bool:
    """Whether ``message`` is a cancel the scenario takes without a word."""
    return bool(run.scenario.get("ignore_cancel")) and message.get("method") == "session/cancel"


def take_in(run: Run, expected: dict[str, Any]) -> None:
    """Read the client's messages until one stands for ``expected``, exiting 99 if one doesn't,
    and note the client's id for a request."""
    received = read_message(run)
    if is_ignored(run, received):
        take_in(run, expected)
        return
    if not is_matching(expected, received):
        sys.stderr.write(f"expected: {json.dumps(expected)}\nreceived: {json.dumps(received)}\n")
        sys.exit(MISMATCH)
    if "method" in expected and "id" in expected:
        run.ids[expected["id"]] = received.get("id")


def idle(run: Run) -> NoReturn:
    """Read and ignore the client's messages until stdin closes, then finish."""
    while True:
        read_message(run)


def replay(run: Run, transcript: list[dict[str, Any]]) -> NoReturn:
    """Play ``transcript``, finishing at ``exit_at`` or idling past its end."""
    exit_at = run.scenario.get("exit_at")
    for index, line in enumerate(transcript):
        if index == exit_at:
            finish(run)
        if line["direction"] == "in":
            take_in(run, line["message"])
        else:
            write_out(run, line["message"])
    if exit_at == len(transcript):
        finish(run)
    idle(run)


def start_run(scenario_path: Path) -> Run:
    """This run, its call recorded with nothing received yet."""
    run = Run(
        scenario_path=scenario_path,
        scenario=json.loads(scenario_path.read_text()),
        record_path=record_path(scenario_path, time.monotonic_ns(), os.getpid()),
    )
    run.record.update(
        argv=sys.argv[2:],
        pid=os.getpid(),
        cwd=os.getcwd(),
        env={name: os.environ[name] for name in RECORDED_ENV if name in os.environ},
        tags=os.environ.get("ORBIT_PROCESS_TAGS", "").split(),
        received=[],
        configs={},
    )
    save_record(run)
    return run


def main() -> None:
    run = start_run(Path(sys.argv[1]))

    def on_term(signum: int, frame: FrameType | None) -> None:
        run.record["terminated_at"] = time.monotonic()
        save_record(run)
        finish(run)

    signal.signal(signal.SIGTERM, on_term)
    replay(run, load_transcript(run.scenario))


if __name__ == "__main__":
    main()
