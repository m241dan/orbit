import subprocess
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.mutation_fakes import make_tree
from tools.mutation_round import build_graph, fingerprint_file, read_blobs

SCENARIOS_PATH = "src/orbit/protocol/scenarios.py"
SCENARIOS_MODULE = "orbit.protocol.scenarios"
SCENARIOS_TEST = "tests.test_protocol_scenarios"
CASES_PATH = "web/src/link/scenarios.cases.json"


def run_git(root: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args]
    result = subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def commit_files(root: Path, files: dict[str, str]) -> str:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "change")
    return run_git(root, "rev-parse", "HEAD")


def test_a_change_to_a_file_the_picked_tests_read_gives_the_file_a_new_fingerprint(
    tmp_path: Path,
) -> None:
    run_git(tmp_path, "init", "-q", "-b", "main")
    first = commit_files(
        tmp_path,
        {
            SCENARIOS_PATH: "def is_waiting(title: str) -> bool:\n    return True\n",
            "tests/test_protocol_scenarios.py": 'READS = ["web/src/link/*.cases.json"]\n',
            CASES_PATH: "[]\n",
        },
    )
    second = commit_files(tmp_path, {CASES_PATH: '[{"title": "new case", "waiting": false}]\n'})
    tree = make_tree({SCENARIOS_TEST: frozenset({SCENARIOS_MODULE})})
    graph = build_graph(replace(tree, reads={SCENARIOS_TEST: ("web/src/link/*.cases.json",)}))
    before = fingerprint_file(graph, SCENARIOS_PATH, read_blobs(tmp_path, first))
    after = fingerprint_file(graph, SCENARIOS_PATH, read_blobs(tmp_path, second))
    assert before != after
