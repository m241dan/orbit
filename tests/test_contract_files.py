from pathlib import Path

import pytest

from orbit.agent.application.ports import ContractFilesFailed
from orbit.agent.domain.pairs import Contract
from orbit.agent.external.contract_files import CONTRACTS_DIR, ContractFiles
from tests.os_errors import DENIED

FILES = {"api/openapi.yaml": "openapi: 3.1.0\n", "README.md": "é\n"}


def make_contract(
    version: int = 1, files: dict[str, str] = FILES, contract_id: str = "c1"
) -> Contract:
    return Contract(contract_id, "p1", version, "GET /items.", files, (), ())


def contracts_in(state: Path) -> ContractFiles:
    return ContractFiles(state / CONTRACTS_DIR)


def read_tree(directory: Path) -> dict[str, str]:
    return {
        str(path.relative_to(directory)): path.read_text(encoding="utf-8")
        for path in directory.rglob("*")
        if path.is_file()
    }


async def test_a_versions_files_are_written_into_a_directory_of_their_own(state: Path) -> None:
    written = await contracts_in(state).write(make_contract())

    assert written == str(state / "contracts" / "c1" / "1")
    assert read_tree(Path(written)) == FILES
    assert [path.name for path in (state / "contracts" / "c1").iterdir()] == ["1"]


async def test_a_version_written_again_is_left_as_it_was(state: Path) -> None:
    contracts = contracts_in(state)
    first = await contracts.write(make_contract())
    (Path(first) / "README.md").write_text("kept\n", encoding="utf-8")

    again = await contracts.write(make_contract(files={"other.txt": "new\n"}))

    assert again == first
    assert read_tree(Path(first)) == {**FILES, "README.md": "kept\n"}
    assert [path.name for path in (state / "contracts" / "c1").iterdir()] == ["1"]


async def test_each_version_gets_its_own_directory(state: Path) -> None:
    contracts = contracts_in(state)
    await contracts.write(make_contract())

    second = await contracts.write(make_contract(2, {"api/openapi.yaml": "openapi: 3.2.0\n"}))

    assert read_tree(Path(second)) == {"api/openapi.yaml": "openapi: 3.2.0\n"}
    assert read_tree(state / "contracts" / "c1" / "1") == FILES


async def test_a_contract_with_no_files_gets_an_empty_directory(state: Path) -> None:
    written = await contracts_in(state).write(make_contract(files={}))

    assert Path(written).is_dir()
    assert read_tree(Path(written)) == {}


async def test_a_contract_id_that_isnt_a_plain_name_is_refused(state: Path) -> None:
    with pytest.raises(ContractFilesFailed, match="isn't a plain name"):
        await contracts_in(state).write(make_contract(contract_id="../c1"))

    assert not (state / "contracts").exists()


@pytest.mark.parametrize("path", ["../escaped.txt", "a/../../escaped.txt", "."])
async def test_a_file_whose_path_would_leave_the_directory_is_refused(
    state: Path, path: str
) -> None:
    with pytest.raises(ContractFilesFailed, match="would leave the contract's directory"):
        await contracts_in(state).write(make_contract(files={path: "out\n"}))

    assert list((state / "contracts" / "c1").iterdir()) == []
    assert not (state / "contracts" / "escaped.txt").exists()


async def test_a_contracts_directory_through_a_symlink_is_refused(
    state: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (state / "contracts").mkdir(parents=True)
    (state / "contracts" / "c1").symlink_to(elsewhere)

    with pytest.raises(ContractFilesFailed, match="lies through a symlink"):
        await contracts_in(state).write(make_contract())

    assert list(elsewhere.iterdir()) == []


async def test_a_version_path_taken_by_a_file_fails_and_leaves_no_staging(state: Path) -> None:
    (state / "contracts" / "c1").mkdir(parents=True)
    (state / "contracts" / "c1" / "1").write_text("in the way\n", encoding="utf-8")

    with pytest.raises(ContractFilesFailed, match="Couldn't write the contract's files"):
        await contracts_in(state).write(make_contract())

    assert [path.name for path in (state / "contracts" / "c1").iterdir()] == ["1"]


async def test_a_contracts_directory_it_cant_write_names_the_version_once_with_the_bare_reason(
    state: Path,
) -> None:
    contracts = state / "contracts"
    contracts.mkdir(parents=True)
    contracts.chmod(0o500)
    try:
        with pytest.raises(ContractFilesFailed) as failed:
            await contracts_in(state).write(make_contract())
    finally:
        contracts.chmod(0o700)

    directory = contracts / "c1" / "1"
    assert str(failed.value) == f"Couldn't write the contract's files in {directory}: {DENIED}"
