"""
:File:      tests/test_tools.py

:Details:   Checks native tool progress and failure logging, retained
            output, and separation of CLI JSON results from stderr logs.

:Date:      2026-12-22
:Author:    Mick K
"""

import json
import logging
import subprocess
import sys

import pytest

from q1q3.model import ConversionError, Report
from q1q3.tools import run_tool


def test_tool_logs_progress_and_retains_native_output(tmp_path, caplog):
    report = Report("test")
    command = [sys.executable, "-c", "import sys; print('WARNING: test warning'); print('native stderr', file=sys.stderr)"]
    with caplog.at_level(logging.DEBUG, logger="q1q3.tools"):
        run_tool(command, tmp_path, tmp_path, 10, report)
    stage = report.stages[0]
    native = (tmp_path / stage["log"]).read_text()
    assert "WARNING: test warning" in native and "native stderr" in native
    assert stage["status"] == "completed" and stage["returncode"] == 0
    assert "Starting" in caplog.text and "completed in" in caplog.text
    assert "working directory:" in caplog.text and str(tmp_path) in caplog.text
    assert any(record.levelno == logging.WARNING and "test warning" in record.message for record in caplog.records)


@pytest.mark.parametrize("failure", ["exit", "timeout", "launch"])
def test_tool_failures_are_logged_and_reported(tmp_path, monkeypatch, caplog, failure):
    def run(command, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if failure == "launch":
            raise FileNotFoundError("missing executable")
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr("q1q3.tools.subprocess.run", run)
    report = Report("test")
    with caplog.at_level(logging.INFO, logger="q1q3.tools"):
        with pytest.raises((ConversionError, FileNotFoundError)):
            run_tool([sys.executable, "-c", "pass"], tmp_path, tmp_path, 1, report)
    assert report.stages[0]["status"] == "failed"
    saved = json.loads((tmp_path / "report.json").read_text())
    assert saved["stages"][0]["status"] == "failed"
    assert any(record.levelno == logging.ERROR and "output log=" in record.message for record in caplog.records)


def test_cli_debug_logs_do_not_pollute_json_output():
    completed = subprocess.run(
        [sys.executable, "-m", "q1q3", "--log-level", "debug", "doctor"],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode in (0, 1)
    assert set(json.loads(completed.stdout)) == {"q3map2", "qbsp", "vis", "light"}
    assert "DEBUG [q1q3.tools]" in completed.stderr
