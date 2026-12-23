"""
:File:      q1q3/web.py

:Details:   Serves the local conversion menu and API, queues conversion
            jobs, persists their state, and packages downloadable artifacts.

:Date:      2026-12-22
:Author:    Mick K
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from copy import deepcopy
from importlib.resources import files
import json
import logging
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .pipeline import Options, convert
from .tools import doctor

LOGGER = logging.getLogger(__name__)
UPLOAD_LIMIT = 512 * 1024 * 1024
STATE_LOCK = threading.RLock()


def write_state(path: Path, state: dict) -> None:
    with STATE_LOCK:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
        temporary.replace(path)


def read_state(path: Path) -> dict:
    with STATE_LOCK:
        return json.loads(path.read_text(encoding="utf-8"))


def initial_progress(compile_bsp: bool) -> dict:
    steps = [
        ("read", "Read source"), ("assets", "Index assets"), ("import", "Import / decompile"),
        ("geometry", "Convert geometry"), ("textures", "Convert textures"), ("write", "Write MAP / WAD"),
    ]
    if compile_bsp:
        steps += [("qbsp", "Compile BSP29"), ("vis", "Calculate visibility"), ("light", "Bake lighting")]
    steps += [("package", "Package downloads")]
    return {
        "phase": "queued", "message": "Waiting for the conversion worker; jobs run one at a time.",
        "completed": None, "total": None, "started_at": None,
        "steps": [{"id": key, "label": label, "status": "pending"} for key, label in steps],
    }


def fail_active_step(state: dict) -> None:
    for step in state.get("progress", {}).get("steps", []):
        if step["status"] == "running":
            step.update(status="failed", finished_at=time.time())


def create_app(data: Path, assets: Path) -> FastAPI:
    jobs = data.resolve() / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    library = assets.resolve()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="q1q3")
    slots = threading.BoundedSemaphore(4)

    @asynccontextmanager
    async def lifespan(app):
        for manifest in jobs.glob("*\\job.json" if os.name == "nt" else "*/job.json"):
            state = read_state(manifest)
            if state["status"] in ("queued", "running"):
                state.update(status="failed", finished_at=time.time(),
                             error="Service restarted; conversion was interrupted. Submit a new job.")
                fail_active_step(state)
                if "progress" in state:
                    state["progress"]["message"] = state["error"]
                write_state(manifest, state)
                LOGGER.warning("Marked interrupted job %s as failed after service restart", state["id"])
        yield
        executor.shutdown(wait=True, cancel_futures=False)

    app = FastAPI(title="Q1Q3 map workshop", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=str(files("q1q3").joinpath("static"))), name="static")

    def job_path(job_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise HTTPException(404, "Job not found.")
        path = jobs / job_id
        if not (path / "job.json").is_file():
            raise HTTPException(404, "Job not found.")
        return path

    def execute(path: Path, state: dict, options: Options) -> None:
        last_update = 0.0
        final_status = "failed"

        def update_progress(phase: str, message: str, completed: int | None = None, total: int | None = None) -> None:
            nonlocal last_update
            current = state["progress"]
            now = time.monotonic()
            changed = current["phase"] != phase or current["message"] != message
            if not changed and now - last_update < 0.5 and (total is None or completed != total):
                return
            timestamp = time.time()
            if current["phase"] != phase:
                for step in current["steps"]:
                    if step["status"] == "running":
                        step.update(status="completed", finished_at=timestamp)
                    if step["id"] == phase:
                        step.update(status="running", started_at=timestamp)
                current["started_at"] = timestamp
            current.update(phase=phase, message=message, completed=completed, total=total)
            write_state(path / "job.json", state)
            last_update = now

        try:
            state["status"] = "running"
            state["started_at"] = time.time()
            write_state(path / "job.json", state)
            LOGGER.info("Job %s started: %s", state["id"], state["source"])
            report = convert(options, progress=update_progress)
            final_status = report.status
        except Exception as exc:
            LOGGER.exception("Conversion job %s failed", state["id"])
            state["error"] = str(exc)
            fail_active_step(state)
        finally:
            try:
                message = "Packaging partial results and logs after a conversion failure" if state["error"] else "Creating the artifact ZIP; large texture sets can take a while"
                update_progress("package", message)
                if options.output.is_dir():
                    shutil.make_archive(str(path / "artifacts-building"), "zip", options.output)
                    (path / "artifacts-building.zip").replace(path / "artifacts.zip")
                for step in state["progress"]["steps"]:
                    if step["status"] == "running":
                        step.update(status="completed", finished_at=time.time())
            except OSError as exc:
                LOGGER.exception("Artifact packaging for job %s failed", state["id"])
                final_status = "failed"
                state["error"] = f"Artifact packaging failed: {exc}"
                fail_active_step(state)
            finally:
                state.update(status=final_status, finished_at=time.time())
                state["progress"]["message"] = (
                    "Job failed. See error details and download available partial results."
                    if final_status == "failed" else "Finished. Download the results and review the manual-fix report."
                )
                write_state(path / "job.json", state)
                slots.release()
                LOGGER.info("Job %s finished: %s; artifacts=%s", state["id"], state["status"], path / "artifacts.zip")

    @app.get("/")
    def home():
        return FileResponse(str(files("q1q3").joinpath("static", "index.html")))

    @app.get("/api/tools")
    def tools():
        return doctor()

    @app.get("/api/jobs")
    def list_jobs():
        manifests = sorted(jobs.glob("*\\job.json" if os.name == "nt" else "*/job.json"),
                           key=lambda path: path.stat().st_mtime, reverse=True)
        return [read_state(path) for path in manifests[:30]]

    @app.post("/api/jobs", status_code=202)
    async def submit(
        source: UploadFile = File(...),
        asset_files: list[UploadFile] = File(default=[]),
        mapping: UploadFile | None = File(default=None),
        map_name: str = Form(default=""),
        compile_bsp: bool = Form(default=False),
        full_vis: bool = Form(default=False),
        max_texture_size: int = Form(default=256),
        patch_subdivisions: int = Form(default=4),
        skip_patches: bool = Form(default=True),
    ):
        suffix = Path(source.filename or "").suffix.casefold()
        if suffix not in (".bsp", ".map", ".pk3"):
            raise HTTPException(400, "Source must be BSP, MAP, or PK3.")
        if max_texture_size not in (32, 64, 128, 256, 512) or not 1 <= patch_subdivisions <= 8:
            raise HTTPException(400, "Invalid texture size or patch subdivisions.")
        if any(Path(item.filename or "").suffix.casefold() != ".pk3" for item in asset_files):
            raise HTTPException(400, "Asset uploads must be PK3 files.")
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "Conversion queue is full (four jobs). Try again after a job finishes.")
        job_id = uuid.uuid4().hex
        path = jobs / job_id
        submitted = False
        total = 0

        async def save(upload: UploadFile, destination: Path) -> None:
            nonlocal total
            with destination.open("wb") as target:
                while chunk := await upload.read(1024 * 1024):
                    total += len(chunk)
                    if total > UPLOAD_LIMIT:
                        raise HTTPException(413, "Combined job uploads exceed 512 MiB. Mount an asset library instead.")
                    target.write(chunk)

        try:
            path.mkdir()
            uploads = path / "uploads"
            uploads.mkdir()
            # Retain only a portable basename, never a browser-provided path.
            stem = re.sub(r"[^a-zA-Z0-9_-]", "_", Path((source.filename or "map").replace("\\", "/")).stem)[:24]
            input_path = uploads / ((stem or "map") + suffix)
            await save(source, input_path)
            sources = [library] if library.is_dir() else []
            for index, asset in enumerate(asset_files):
                asset_path = uploads / f"asset-{index:03d}.pk3"
                await save(asset, asset_path)
                sources.append(asset_path)
            mapping_path = None
            if mapping and mapping.filename:
                mapping_path = uploads / "mapping.csv"
                await save(mapping, mapping_path)
            options = Options(
                source=input_path, output=path / "output", assets=sources, mapping=mapping_path,
                map_name=map_name.strip() or None, compile=compile_bsp, full_vis=full_vis,
                max_texture_size=max_texture_size, patch_subdivisions=patch_subdivisions,
                skip_patches=skip_patches,
            )
            state = {
                "id": job_id, "source": input_path.name, "status": "queued", "error": None,
                "created_at": time.time(), "started_at": None, "finished_at": None,
                "progress": initial_progress(compile_bsp),
            }
            write_state(path / "job.json", state)
            LOGGER.info("Job %s queued: %s (%d uploaded bytes)", job_id, input_path.name, total)
            executor.submit(execute, path, deepcopy(state), options)
            submitted = True
            return state
        except OSError as exc:
            LOGGER.exception("Saving job upload failed")
            raise HTTPException(500, f"Could not save uploads: {exc}") from exc
        finally:
            await source.close()
            for upload in asset_files:
                await upload.close()
            if mapping:
                await mapping.close()
            if not submitted:
                slots.release()
                if path.exists():
                    shutil.rmtree(path)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        path = job_path(job_id)
        state = read_state(path / "job.json")
        active = state["status"] in ("queued", "running")
        now = time.time()
        end = state.get("finished_at") or now
        start = state.get("started_at") or state.get("created_at")
        state["elapsed_seconds"] = max(0, round(end - start, 1)) if start is not None else None
        phase_start = state.get("progress", {}).get("started_at")
        state["phase_elapsed_seconds"] = max(0, round(end - phase_start, 1)) if phase_start is not None else None
        logs = sorted((path / "output").glob("[0-9][0-9]-*.log"))
        state["log"] = None
        if logs:
            latest = logs[-1]
            with latest.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - 8192))
                tail = stream.read(8192).decode("utf-8", errors="replace")
            state["log"] = {"name": latest.name, "tail": tail,
                            "age_seconds": max(0, round(now - latest.stat().st_mtime, 1))}
        report = path / "output" / "report.json"
        # A report is read only after the worker finishes, so readers never see half-written JSON.
        if not active and report.is_file():
            state["report"] = json.loads(report.read_text(encoding="utf-8"))
        state["download"] = f"/api/jobs/{job_id}/download" if not active and (path / "artifacts.zip").is_file() else None
        return state

    @app.get("/api/jobs/{job_id}/download")
    def download(job_id: str):
        path = job_path(job_id)
        state = read_state(path / "job.json")
        archive = path / "artifacts.zip"
        if state["status"] in ("queued", "running") or not archive.is_file():
            raise HTTPException(409, "Artifacts are not ready.")
        return FileResponse(archive, media_type="application/zip", filename=f"q1q3-{job_id[:8]}.zip")

    return app
