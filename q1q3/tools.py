"""
:File:      q1q3/tools.py

:Details:   Discovers and executes native map tools with logging and
            timeouts, inspects Q3/QL BSP headers, and validates BSP29 output.

:Date:      2026-12-22
:Author:    Mick K
"""

import json
import logging
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time

from .model import ConversionError, Report

TOOL_NAMES = ("q3map2", "qbsp", "vis", "light")
LOGGER = logging.getLogger(__name__)


def find_tool(name: str, override: str | None = None) -> str:
    value = override or os.environ.get("Q1Q3_" + name.upper()) or name
    found = shutil.which(value)
    if not found:
        LOGGER.debug("Could not resolve %s executable: %s", name, value)
        raise ConversionError(f"Cannot find {name}: {value!r}. Install the tool, add it to PATH, or set Q1Q3_{name.upper()}.")
    resolved = str(Path(found).resolve())
    LOGGER.debug("Resolved %s executable: %s", name, resolved)
    return resolved


def doctor() -> dict:
    result = {}
    for name in TOOL_NAMES:
        try:
            result[name] = {"available": True, "path": find_tool(name)}
        except ConversionError as exc:
            result[name] = {"available": False, "error": str(exc)}
    return result


def run_tool(command: list[str], cwd: Path, output: Path, timeout: int, report: Report) -> None:
    name = Path(command[0]).stem
    log_path = output / f"{len(report.stages) + 1:02d}-{name}.log"
    stage = {"tool": name, "command": command, "log": log_path.name, "status": "running"}
    report.stages.append(stage)
    report.write(output)
    started = time.monotonic()
    LOGGER.info("Starting %s; timeout=%ss; output log=%s", name, timeout, log_path)
    LOGGER.debug("Command: %s; working directory: %s", json.dumps(command), cwd)
    try:
        with log_path.open("wb") as log:
            log.write((json.dumps(command) + "\n").encode())
            log.flush()
            completed = subprocess.run(
                command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                timeout=timeout, check=False, shell=False,
            )
        stage["returncode"] = completed.returncode
        if completed.returncode:
            raise ConversionError(f"{name} exited with code {completed.returncode}. See {log_path.name}.")
        stage["status"] = "completed"
    except subprocess.TimeoutExpired as exc:
        stage["status"] = "failed"
        LOGGER.error("%s timed out after %ss; output log=%s", name, timeout, log_path)
        raise ConversionError(f"{name} exceeded {timeout} seconds. See {log_path.name}.") from exc
    except (OSError, ConversionError) as exc:
        stage["status"] = "failed"
        LOGGER.error("%s failed: %s; output log=%s", name, exc, log_path)
        raise
    finally:
        stage["seconds"] = round(time.monotonic() - started, 3)
        LOGGER.info("%s %s in %.3fs (exit code=%s)", name, stage["status"], stage["seconds"],
                    stage.get("returncode", "unavailable"))
        report.write(output)
    text = log_path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        if "warning" in line.casefold():
            LOGGER.warning("%s: %s", name, line[:500])
            report.warn("tool_warning", "Compiler/decompiler warnings require review; see full stage logs.", line[:500])


def inspect_bsp(data: bytes) -> dict:
    if len(data) < 144 or data[:4] != b"IBSP":
        raise ConversionError("Expected an IBSP Quake III (46) or Quake Live (47) BSP.")
    version = struct.unpack_from("<i", data, 4)[0]
    if version not in (46, 47):
        raise ConversionError(f"Unsupported IBSP version {version}; only Q3 46 and QL 47 are accepted.")
    lumps = [struct.unpack_from("<ii", data, 8 + index * 8) for index in range(17)]
    for offset, length in lumps:
        if offset < 0 or length < 0 or offset + length > len(data):
            raise ConversionError("BSP has an out-of-bounds lump.")
    shader_offset, shader_length = lumps[1]
    surface_offset, surface_length = lumps[13]
    if shader_length % 72 or surface_length % 104:
        raise ConversionError("Invalid Q3/QL shader or surface lump length.")
    shaders = [
        data[position:position + 64].split(b"\0", 1)[0].decode("ascii", errors="replace")
        for position in range(shader_offset, shader_offset + shader_length, 72)
    ]
    surfaces = {"planar": 0, "patch": 0, "triangle_soup": 0, "flare": 0}
    for position in range(surface_offset, surface_offset + surface_length, 104):
        kind = struct.unpack_from("<i", data, position + 8)[0]
        key = {1: "planar", 2: "patch", 3: "triangle_soup", 4: "flare"}.get(kind, "other")
        surfaces[key] = surfaces.get(key, 0) + 1
    return {"format": "quakelive" if version == 47 else "quake3", "version": version,
            "shaders": shaders, "surfaces": surfaces}


def validate_quake_bsp(path: Path) -> None:
    data = path.read_bytes()
    if len(data) < 124 or struct.unpack_from("<i", data)[0] != 29:
        raise ConversionError("Compiler did not produce standard Quake BSP29. BSP2 is not a stock QuakeWorld target.")
    lumps = [struct.unpack_from("<ii", data, 4 + index * 8) for index in range(15)]
    if any(offset < 0 or size < 0 or offset + size > len(data) for offset, size in lumps):
        raise ConversionError("Compiled Quake BSP has an invalid lump directory.")
    if not lumps[1][1] or not lumps[5][1] or not lumps[14][1]:
        raise ConversionError("Compiled BSP lacks planes, nodes, or models.")
