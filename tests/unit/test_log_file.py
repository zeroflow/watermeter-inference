"""A log file that cannot be opened does not stop the service: the container log says so."""

import logging

import pytest

from tests.unit.test_published_value import read, run, usage


@pytest.mark.parametrize("where", ["directory", "below a file", "no directory in the name"])
def test_service_starts_without_the_log_file(tmp_path, monkeypatch, caplog, where):
    (tmp_path / "blocker").write_text("a file")
    monkeypatch.chdir(tmp_path)
    file = {"directory": str(tmp_path), "below a file": str(tmp_path / "blocker" / "app.log")}.get(where, "")
    file = file or "\0secret-name"

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.34)
        assert usage(b) == 12.34

    run(tmp_path, monkeypatch, scenario, logging={"file": file})
    messages = [r.getMessage() for r in caplog.records if "log file" in r.getMessage()]
    assert len(messages) == 1 and "container log" in messages[0]
    assert str(tmp_path) not in messages[0] and "secret-name" not in messages[0]


def test_log_file_is_used(tmp_path, monkeypatch):
    file = tmp_path / "logs" / "app.log"

    async def scenario(b):
        logging.getLogger("watermeter").warning("a line")

    run(tmp_path, monkeypatch, scenario, logging={"file": str(file)})
    assert "a line" in file.read_text()
