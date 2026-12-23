"""
:File:      tests/test_web.py

:Details:   Covers web job submission, conversion results, artifact
            downloads, failed jobs, and recovery after service restarts.

:Date:      2026-12-22
:Author:    Mick K
"""

import io
import json
import threading
import time
import zipfile

from fastapi.testclient import TestClient

from q1q3.pipeline import convert
from q1q3.web import create_app, initial_progress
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
        page = client.get("/").text
        assert 'name="skip_patches" type="checkbox" checked' in page
        assert 'name="compile_bsp" type="checkbox" checked' not in page
        response = client.post("/api/jobs", files={"source": ("room.map", room_text(with_patch=True))},
                               data={})
        assert response.status_code == 202
        state = wait_for_job(client, response.json()["id"])
        assert state["status"] == "needs_attention"
        assert all(step["status"] == "completed" for step in state["progress"]["steps"])
        assert state["finished_at"] >= state["started_at"]
        assert state["report"]["metrics"]["output_brushes"] == 6
        assert state["report"]["metrics"]["omitted_patches"] == 1
        assert state["report"]["issues"]["omitted_patch"]["count"] == 1
        assert state["report"]["metrics"]["compiled"] is False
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
    progress = initial_progress(True)
    progress["phase"] = "vis"
    next(step for step in progress["steps"] if step["id"] == "vis")["status"] = "running"
    (interrupted / "job.json").write_text(json.dumps({"id": "a" * 32, "status": "running", "progress": progress}))
    with TestClient(create_app(data, tmp_path / "assets")) as client:
        restarted = client.get("/api/jobs/" + "a" * 32).json()
        assert restarted["status"] == "failed"
        assert next(step for step in restarted["progress"]["steps"] if step["id"] == "vis")["status"] == "failed"
        response = client.post("/api/jobs", files={"source": ("bad.map", b"broken")},
                               data={"compile_bsp": "false"})
        state = wait_for_job(client, response.json()["id"])
        assert state["status"] == "failed" and state["error"]
        assert state["report"]["status"] == "failed"
        assert next(step for step in state["progress"]["steps"] if step["id"] == "import")["status"] == "failed"
        assert client.get(state["download"]).status_code == 200


def test_live_progress_queued_jobs_and_bounded_log_tail(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def paused_conversion(options, progress):
        def update(phase, message, completed, total):
            progress(phase, message, completed, total)
            if phase == "textures" and completed == 0:
                # Active jobs must not read a report while the worker is writing it.
                (options.output / "report.json").write_text('{"status":')
                (options.output / "01-qbsp.log").write_text("x" * 20000 + "\nLatest compiler activity\n")
                entered.set()
                if not release.wait(10):
                    raise TimeoutError("Test did not release conversion")
        return convert(options, progress=update)

    monkeypatch.setattr("q1q3.web.convert", paused_conversion)
    with TestClient(create_app(tmp_path / "data", tmp_path / "assets")) as client:
        try:
            response = client.post("/api/jobs", files={"source": ("room.map", room_text())},
                                   data={"compile_bsp": "false"})
            job_id = response.json()["id"]
            assert entered.wait(5)
            running = client.get(f"/api/jobs/{job_id}").json()
            assert running["status"] == "running"
            assert running["progress"]["phase"] == "textures"
            assert running["progress"]["completed"] == 0
            assert running["progress"]["total"] == 36
            assert running["elapsed_seconds"] >= 0 and running["phase_elapsed_seconds"] >= 0
            assert "report" not in running and running["download"] is None
            assert len(running["log"]["tail"].encode()) <= 8192
            assert running["log"]["tail"].splitlines()[-1] == "Latest compiler activity"
            queued = client.post("/api/jobs", files={"source": ("second.map", room_text())},
                                 data={"compile_bsp": "false"}).json()
            waiting = client.get("/api/jobs/" + queued["id"]).json()
            assert waiting["status"] == "queued" and waiting["started_at"] is None
            assert waiting["progress"]["phase"] == "queued"
            assert all(step["status"] == "pending" for step in waiting["progress"]["steps"])
        finally:
            release.set()
        assert wait_for_job(client, job_id)["status"] == "needs_attention"
        assert wait_for_job(client, queued["id"])["status"] == "needs_attention"


def test_packaging_remains_running_until_archive_is_ready(tmp_path, monkeypatch):
    import shutil

    entered = threading.Event()
    release = threading.Event()
    make_archive = shutil.make_archive

    def paused_archive(*args, **kwargs):
        archive = make_archive(*args, **kwargs)
        entered.set()
        if not release.wait(10):
            raise TimeoutError("Test did not release packaging")
        return archive

    monkeypatch.setattr("q1q3.web.shutil.make_archive", paused_archive)
    with TestClient(create_app(tmp_path / "data", tmp_path / "assets")) as client:
        try:
            response = client.post("/api/jobs", files={"source": ("room.map", room_text())},
                                   data={"compile_bsp": "false"})
            job_id = response.json()["id"]
            assert entered.wait(5)
            state = client.get(f"/api/jobs/{job_id}").json()
            assert state["status"] == "running" and state["progress"]["phase"] == "package"
            assert state["finished_at"] is None and state["download"] is None
            assert client.get(f"/api/jobs/{job_id}/download").status_code == 409
        finally:
            release.set()
        final = wait_for_job(client, job_id)
        assert final["status"] == "needs_attention" and final["download"]
        assert all(step["status"] == "completed" for step in final["progress"]["steps"])
        assert client.get(f"/api/jobs/{job_id}").json()["elapsed_seconds"] == final["elapsed_seconds"]
