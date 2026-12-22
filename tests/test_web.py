"""
:File:      tests/test_web.py

:Details:   Covers web job submission, conversion results, artifact
            downloads, failed jobs, and recovery after service restarts.

:Date:      2026-12-22
:Author:    Mick K
"""

import io
import json
import time
import zipfile

from fastapi.testclient import TestClient

from q1q3.web import create_app
from fixtures import room_text


def wait_for_job(client, job_id):
    for _ in range(100):
        result = client.get(f"/api/jobs/{job_id}").json()
        if result["status"] not in ("queued", "running"):
            return result
        time.sleep(0.05)
    raise AssertionError("Job did not finish")


def test_web_conversion_and_download(tmp_path):
    app = create_app(tmp_path / "data", tmp_path / "assets")
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        response = client.post("/api/jobs", files={"source": ("room.map", room_text())},
                               data={"compile_bsp": "false"})
        assert response.status_code == 202
        state = wait_for_job(client, response.json()["id"])
        assert state["status"] == "needs_attention"
        assert state["report"]["metrics"]["output_brushes"] == 6
        download = client.get(state["download"])
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert {"room.map", "room.wad", "report.json", "report.txt"} <= set(archive.namelist())
            assert not any(name.endswith(".pk3") for name in archive.namelist())
        assert client.get("/api/jobs/not-a-job").status_code == 404
        assert client.post("/api/jobs", files={"source": ("run.exe", b"no")}).status_code == 400


def test_failed_job_and_restart_recovery(tmp_path):
    data = tmp_path / "data"
    interrupted = data / "jobs" / ("a" * 32)
    interrupted.mkdir(parents=True)
    (interrupted / "job.json").write_text(json.dumps({"id": "a" * 32, "status": "running"}))
    with TestClient(create_app(data, tmp_path / "assets")) as client:
        assert client.get("/api/jobs/" + "a" * 32).json()["status"] == "failed"
        response = client.post("/api/jobs", files={"source": ("bad.map", b"broken")},
                               data={"compile_bsp": "false"})
        state = wait_for_job(client, response.json()["id"])
        assert state["status"] == "failed" and state["error"]
        assert state["report"]["status"] == "failed"
        assert client.get(state["download"]).status_code == 200
