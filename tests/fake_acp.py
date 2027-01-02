"""Stand-in for an ACP agent replaying a transcript, run as ``python fake_acp.py SCENARIO.json
[args...]``: the lines of the fixture ``transcript`` names in ``tests/fixtures/kiro/acp/``, then the
scenario's ``messages``. Each message the client sends must match the transcript's next ``in`` line,
or it exits 99, and a ``gate`` line holds the replay until its ``path``, a FIFO, is written and
closed; ``exit_at``, ``exit``, ``stderr``, ``ignore_cancel`` and ``agents_dir`` shape the
run, and each run records what it received in ``SCENARIO.json.calls.<start>-<pid>``."""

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
    scenario_path: Path
    scenario: dict[str, Any]
    record_path: Path
    record: dict[str, Any] = field(default_factory=dict)
    ids: dict[Any, Any] = field(default_factory=dict)


def load_transcript(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    name = scenario.get("transcript")
    text = (FIXTURES / name).read_text() if name else ""
    replayed = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [*replayed, *scenario.get("messages", [])]


def record_path(scenario_path: Path, start_ns: int, pid: int) -> Path:
    return scenario_path.with_name(f"{scenario_path.name}.calls.{start_ns:020d}-{pid}")


def read_calls(scenario_path: Path) -> list[dict[str, Any]]:
    paths = sorted(scenario_path.parent.glob(f"{scenario_path.name}.calls.*"))
    return [json.loads(path.read_text()) for path in paths]


def save_record(run: Run) -> None:
    staged = run.record_path.with_name(f".{run.record_path.name}.tmp")
    staged.write_text(json.dumps(run.record) + "\n")
    os.replace(staged, run.record_path)


def named_config(message: dict[str, Any]) -> str | None:
    params = message.get("params") or {}
    names = {
        "session/new": (params.get("_meta") or {}).get("kiro", {}).get("modeId"),
        "session/set_mode": params.get("modeId"),
    }
    name = names.get(str(message.get("method")))
    return name if isinstance(name, str) else None


def note_received(run: Run, message: dict[str, Any]) -> None:
    run.record["received"].append(message)
    name = named_config(message)
    agents_dir = run.scenario.get("agents_dir")
    path = Path(agents_dir) / f"{name}.json" if name and agents_dir else None
    if path is not None and path.exists():
        run.record["configs"][name] = json.loads(path.read_text())
    save_record(run)


def finish(run: Run) -> NoReturn:
    sys.stderr.write(run.scenario.get("stderr", ""))
    sys.stderr.flush()
    sys.exit(int(run.scenario.get("exit", 0)))


def is_matching(expected: dict[str, Any], received: dict[str, Any]) -> bool:
    return expected.get("method") == received.get("method")


def write_out(run: Run, message: dict[str, Any]) -> None:
    is_response = "method" not in message and "id" in message
    sent = {**message, "id": run.ids.get(message["id"], message["id"])} if is_response else message
    sys.stdout.write(json.dumps(sent) + "\n")
    sys.stdout.flush()


def read_message(run: Run) -> dict[str, Any]:
    line = sys.stdin.readline()
    if not line:
        finish(run)
    if not line.strip():
        return read_message(run)
    message: dict[str, Any] = json.loads(line)
    note_received(run, message)
    return message


def is_ignored(run: Run, message: dict[str, Any]) -> bool:
    return bool(run.scenario.get("ignore_cancel")) and message.get("method") == "session/cancel"


def take_in(run: Run, expected: dict[str, Any]) -> None:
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
    while True:
        read_message(run)


def play(run: Run, line: dict[str, Any]) -> None:
    match line["direction"]:
        case "in":
            take_in(run, line["message"])
        case "gate":
            Path(line["path"]).read_text()
        case _:
            write_out(run, line["message"])


def replay(run: Run, transcript: list[dict[str, Any]]) -> NoReturn:
    exit_at = run.scenario.get("exit_at")
    for index, line in enumerate(transcript):
        if index == exit_at:
            finish(run)
        play(run, line)
    if exit_at == len(transcript):
        finish(run)
    idle(run)


def start_run(scenario_path: Path) -> Run:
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
