"""`${NAME}` variables in test and lab files: expanded at load, saved expanded, never on replay."""

from pathlib import Path

import pytest

from network_toolkit import labtest

RUN = Path(__file__).parent / "fixtures" / "lab-runs" / "cable-delay"


def _write(tmp_path: Path, test_text: str, lab_text: str) -> Path:
    (tmp_path / "lab").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "lab" / "lab.yaml").write_text(lab_text, encoding="utf-8")
    test = tmp_path / "tests" / "cable-delay.yaml"
    test.write_text(test_text, encoding="utf-8")
    return test


@pytest.fixture
def files(tmp_path: Path) -> Path:
    lab_text = (RUN / "lab.yaml").read_text(encoding="utf-8")
    lab_text = lab_text.replace("expected: none", 'expected: "${STP_MODE}"', 1)
    test_text = (RUN / "test.yaml").read_text(encoding="utf-8")
    test_text = test_text.replace(
        "purpose: Delay", "purpose: ${PURPOSE_PREFIX:-Delay}", 1
    )
    return _write(tmp_path, test_text, lab_text)


def test_variables_are_expanded_and_kept_expanded(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STP_MODE", "none")
    monkeypatch.delenv("PURPOSE_PREFIX", raising=False)

    test = labtest.load_test(files)

    assert test.state_checks[1].checks[0].expected == "none"
    assert test.purpose.startswith("Delay traffic")
    assert "${" not in test.lab_text
    assert "${" not in test.text
    assert 'expected: "none"' in test.lab_text


def test_a_set_variable_replaces_the_default(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STP_MODE", "none")
    monkeypatch.setenv("PURPOSE_PREFIX", "Slow")

    assert labtest.load_test(files).purpose.startswith("Slow traffic")


def test_an_unset_variable_names_itself_the_file_and_the_line(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STP_MODE", raising=False)

    with pytest.raises(labtest.LabTestError) as raised:
        labtest.load_test(files)

    assert raised.value.message == (
        f"{files.parent / '..' / 'lab' / 'lab.yaml'}: line 26: "
        "the environment variable STP_MODE is not set; "
        "set it or write ${STP_MODE:-default}"
    )


def test_saved_files_load_without_the_variables(
    files: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STP_MODE", "none")
    test = labtest.load_test(files)
    folder = tmp_path / "evidence"
    folder.mkdir()
    (folder / labtest.TEST_FILE).write_text(test.text, encoding="utf-8")
    (folder / labtest.LAB_FILE).write_text(test.lab_text, encoding="utf-8")
    monkeypatch.delenv("STP_MODE")

    saved = labtest.load_test(folder / labtest.TEST_FILE, folder / labtest.LAB_FILE)

    assert saved.lab_text == test.lab_text
    assert saved.state_checks == test.state_checks


def test_saved_files_are_not_expanded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "evidence"
    folder.mkdir()
    lab_text = (RUN / "lab.yaml").read_text(encoding="utf-8")
    (folder / labtest.LAB_FILE).write_text(lab_text, encoding="utf-8")
    test_text = (RUN / "test.yaml").read_text(encoding="utf-8")
    test_text = test_text.replace("purpose: Delay", "purpose: ${PURPOSE_PREFIX}", 1)
    (folder / labtest.TEST_FILE).write_text(test_text, encoding="utf-8")
    monkeypatch.setenv("PURPOSE_PREFIX", "Slow")

    saved = labtest.load_test(folder / labtest.TEST_FILE, folder / labtest.LAB_FILE)

    assert saved.purpose.startswith("${PURPOSE_PREFIX} traffic")
