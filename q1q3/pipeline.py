"""
:File:      q1q3/pipeline.py

:Details:   Coordinates map import, entity and geometry conversion,
            texture packaging, reporting, and optional BSP29 compilation.

:Date:      2026-12-22
:Author:    Mick K
"""

from dataclasses import dataclass, field
from importlib.resources import files
import logging
from pathlib import Path, PurePosixPath
import re
import struct
import tempfile
import time
import zipfile

from PIL import Image

from .assets import Asset, Assets, archive_map
from .entities import convert_entities
from .geometry import patch_brushes
from .mapfile import Parser, render
from .model import ConversionError, ProgressCallback, Report
from .textures import Textures, load_mapping
from .tools import find_tool, inspect_bsp, run_tool, validate_quake_bsp

LOGGER = logging.getLogger(__name__)


@dataclass
class Options:
    source: Path
    output: Path
    assets: list[Path] = field(default_factory=list)
    mapping: Path | None = None
    map_name: str | None = None
    compile: bool = False
    max_texture_size: int = 256
    patch_subdivisions: int = 4
    patch_thickness: float = 2.0
    skip_patches: bool = True
    timeout: int = 600
    full_vis: bool = False
    tools: dict[str, str] = field(default_factory=dict)


def source_data(source: Path, map_name: str | None = None) -> tuple[str, bytes]:
    if source.suffix.casefold() == ".pk3":
        return archive_map(source, map_name)
    if source.suffix.casefold() not in (".bsp", ".map"):
        raise ConversionError("Input must be .bsp, .map, or .pk3.")
    return source.name, Asset(source).read()


def inspect(source: Path, map_name: str | None = None) -> dict:
    LOGGER.info("Inspecting %s", source)
    name, data = source_data(source, map_name)
    if name.casefold().endswith(".bsp"):
        return {"map": name, **inspect_bsp(data)}
    entities = Parser(data.decode("utf-8-sig")).parse()
    return {
        "map": name, "format": "map",
        "entities": len(entities),
        "brushes": sum(len(entity.brushes) for entity in entities),
        "patches": sum(len(entity.patches) for entity in entities),
        "materials": sorted({face.texture for entity in entities for brush in entity.brushes for face in brush.faces}
                            | {patch.texture for entity in entities for patch in entity.patches}),
    }


def convert(options: Options, progress: ProgressCallback | None = None) -> Report:
    def notify(phase: str, message: str, completed: int | None = None, total: int | None = None) -> None:
        if progress is not None:
            progress(phase, message, completed, total)

    if options.max_texture_size not in (32, 64, 128, 256, 512):
        raise ConversionError("Maximum texture size must be 32, 64, 128, 256, or 512.")
    if not 1 <= options.patch_subdivisions <= 8 or not 0.125 <= options.patch_thickness <= 32:
        raise ConversionError("Patch subdivisions must be 1-8 and thickness 0.125-32.")
    if options.timeout < 1:
        raise ConversionError("Tool timeout must be positive.")
    output = options.output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ConversionError(f"Output directory is not empty: {output}. Choose a new directory.")
    output.mkdir(parents=True, exist_ok=True)
    report = Report(str(options.source))
    report.write(output)
    started = time.monotonic()
    LOGGER.info("Converting %s -> %s (compile=%s)", options.source, output, options.compile)
    try:
        notify("read", "Reading the source map or PK3 package")
        name, data = source_data(options.source.resolve(), options.map_name)
        stem = PurePosixPath(name.replace("\\", "/")).stem
        # A short portable name also avoids legacy Quake engine path limits.
        stem = re.sub(r"[^a-zA-Z0-9_-]", "_", stem)[:24] or "converted"
        asset_sources = list(options.assets)
        if options.source.suffix.casefold() == ".pk3":
            asset_sources.append(options.source)
        notify("assets", "Indexing textures and shader scripts; large asset libraries can take a while")
        assets = Assets(asset_sources, report)
        LOGGER.info("Indexed %d asset files and %d shaders", len(assets.files), len(assets.shaders))
        mapping = load_mapping(Path(str(files("q1q3").joinpath("data", "texture-map.csv"))))
        mapping = load_mapping(options.mapping, mapping)
        LOGGER.debug("Loaded %d texture name mappings", len(mapping))
        notify("import", "Importing the source MAP")
        if name.casefold().endswith(".bsp"):
            info = inspect_bsp(data)
            report.metrics["source_format"] = info["format"]
            report.metrics["source_surfaces"] = info["surfaces"]
            LOGGER.info("Detected %s BSP%d with %d shaders", info["format"], info["version"], len(info["shaders"]))
            if info["surfaces"].get("triangle_soup") or info["surfaces"].get("flare"):
                report.warn("render_surfaces", "Q3 mesh/model surfaces and flares are not reconstructed as render geometry; collision brushes may survive.")
            q3map2 = find_tool("q3map2", options.tools.get("q3map2"))
            notify("import", f"Preparing assets and decompiling {info['format']} BSP{info['version']} with q3map2")
            with tempfile.TemporaryDirectory(prefix="q1q3-") as temporary:
                work = Path(temporary)
                game = work / "baseq3"
                assets.stage(game, info["shaders"])
                bsp = game / "maps" / "source.bsp"
                bsp.parent.mkdir(parents=True, exist_ok=True)
                bsp.write_bytes(data)
                run_tool(
                    [q3map2, "-fs_basepath", str(work), "-fs_game", "baseq3", "-game", info["format"],
                     "-convert", "-format", "map_220", str(bsp)],
                    work, output, options.timeout, report,
                )
                exported = bsp.with_name("source_converted.map")
                if not exported.is_file():
                    raise ConversionError("q3map2 did not produce source_converted.map; use NetRadiant-custom with map_220 support.")
                data = exported.read_bytes()
            report.warn("decompilation", "BSP decompilation is lossy: original grouping, editor metadata and some surface UVs cannot be recovered exactly.")
        text = data.decode("utf-8-sig")
        original = output / "original"
        original.mkdir()
        (original / "source.map").write_text(text, encoding="utf-8")
        notify("import", "Parsing imported brush geometry and entities")
        entities = Parser(text).parse()
        report.metrics.update({
            "source_entities": len(entities),
            "source_brushes": sum(len(entity.brushes) for entity in entities),
            "source_patches": sum(len(entity.patches) for entity in entities),
        })
        LOGGER.info("Parsed %d entities, %d brushes and %d patches", report.metrics["source_entities"],
                    report.metrics["source_brushes"], report.metrics["source_patches"])
        notify("geometry", "Mapping gameplay entities and utility brushes")
        entities = convert_entities(entities, report, assets)
        patch_total = sum(len(entity.patches) for entity in entities)
        patch_count = 0
        omitted_patches = 0
        patch_message = (
            "Omitting curved patch surfaces"
            if options.skip_patches else "Approximating curved patches with brushes"
        )
        notify("geometry", patch_message, 0, patch_total)
        for entity in entities:
            for patch in entity.patches:
                if options.skip_patches:
                    omitted_patches += 1
                    report.warn("omitted_patch", "Curved patch surfaces were omitted; rebuild them manually in an editor.",
                                patch.texture)
                else:
                    brushes, degenerate = patch_brushes(patch, options.patch_subdivisions, options.patch_thickness)
                    entity.brushes.extend(brushes)
                    report.warn("patch_approximation", "Curves were tessellated into thin solid brushes. Check seams, back-face thickness, collision and brush limits.",
                                f"{patch.texture}: {len(brushes)} brushes, {degenerate} degenerate triangles omitted")
                    if degenerate:
                        report.warn("degenerate_patch", "Degenerate patch triangles were omitted.", patch.texture)
                patch_count += 1
                notify("geometry", patch_message, patch_count, patch_total)
            entity.patches.clear()
        textures = Textures(assets, mapping, output, options.max_texture_size, report)
        LOGGER.info("Converting textures and writing MAP/WAD artifacts")
        face_total = sum(len(brush.faces) for entity in entities for brush in entity.brushes)
        face_count = 0
        notify("textures", "Resolving textures and adjusting brush-face UVs", 0, face_total)
        for entity in entities:
            for brush in entity.brushes:
                for face in brush.faces:
                    if face.flags and int(float(face.flags[0])) & 0x08000000:
                        report.warn("detail", "Q3 detail flags were removed; these brushes become structural.", face.texture)
                    textures.apply(face)
                    face_count += 1
                    notify("textures", "Resolving textures and adjusting brush-face UVs", face_count, face_total)
        wad_path = output / f"{stem}.wad"
        notify("write", "Quantizing texture mipmaps and writing MAP/WAD files")
        textures.write_wad(wad_path)
        entities[0].properties["wad"] = wad_path.name
        map_path = output / f"{stem}.map"
        map_path.write_text(render(entities), encoding="utf-8")
        spawn_count = sum(entity.properties.get("classname") == "info_player_deathmatch" for entity in entities)
        if not spawn_count:
            report.warn("deathmatch_spawn", "No deathmatch spawn survives conversion. Add info_player_deathmatch before playing QuakeWorld.")
        report.metrics.update({
            "output_entities": len(entities),
            "output_brushes": sum(len(entity.brushes) for entity in entities),
            "omitted_patches": omitted_patches,
            "textures": len(textures.images),
            "missing_textures": report.issues.get("missing_texture", {}).get("count", 0),
            "deathmatch_spawns": spawn_count,
            "compiled": False,
            "output_map": map_path.name,
            "output_wad": wad_path.name,
        })
        if options.compile:
            compile_map(options, map_path, report, progress=notify)
            report.metrics["compiled"] = True
        report.status = "needs_attention" if report.issues else "completed"
        report.write(output)
        for code, issue in report.issues.items():
            LOGGER.warning("%s: %s (occurrences=%d)", code, issue["message"], issue["count"])
            LOGGER.debug("%s examples: %s", code, issue["examples"])
        LOGGER.info("Conversion %s in %.3fs: %d brushes, %d textures, %d missing textures; report=%s",
                    report.status, time.monotonic() - started, report.metrics["output_brushes"],
                    report.metrics["textures"], report.metrics["missing_textures"], output / "report.json")
        return report
    except (OSError, ValueError, struct.error, zipfile.BadZipFile, Image.DecompressionBombError) as exc:
        report.status = "failed"
        report.error = str(exc)
        report.write(output)
        LOGGER.error("Conversion failed after %.3fs: %s; report=%s",
                     time.monotonic() - started, exc, output / "report.json")
        LOGGER.debug("Conversion failure details", exc_info=True)
        if isinstance(exc, ConversionError):
            raise
        raise ConversionError(str(exc)) from exc


def compile_map(options: Options, path: Path, report: Report, progress: ProgressCallback | None = None) -> None:
    if progress is not None:
        progress("qbsp", f"Compiling Quake BSP29 with qbsp (timeout: {options.timeout}s)", None, None)
    tools = {name: find_tool(name, options.tools.get(name)) for name in ("qbsp", "vis", "light")}
    output = path.parent
    run_tool([tools["qbsp"], path.name], output, output, options.timeout, report)
    bsp = path.with_suffix(".bsp")
    if not bsp.is_file():
        raise ConversionError("qbsp did not produce a BSP. See its log.")
    if any(path.with_suffix(suffix).exists() for suffix in (".pts", ".lin")):
        raise ConversionError("qbsp found a leak. Fix the editable MAP using the pointfile; VIS/light were not run.")
    if not path.with_suffix(".prt").is_file():
        raise ConversionError("qbsp did not produce a portal file; the map may be leaked or empty. VIS/light were not run.")
    validate_quake_bsp(bsp)
    if progress is not None:
        mode = "full" if options.full_vis else "fast preview"
        progress("vis", f"Calculating {mode} visibility; this can be slow (timeout: {options.timeout}s)", None, None)
    run_tool([tools["vis"], *([] if options.full_vis else ["-fast"]), bsp.name],
             output, output, options.timeout, report)
    if progress is not None:
        progress("light", f"Baking lighting with light -extra4 (timeout: {options.timeout}s)", None, None)
    run_tool([tools["light"], "-extra4", bsp.name], output, output, options.timeout, report)
    validate_quake_bsp(bsp)
    report.metrics["output_bsp"] = bsp.name
    report.warn("engine_review", "BSP29 compilation succeeded, not a gameplay certification. Test collision, spawns, lighting, limits and balance in your QuakeWorld server/client.")
    if not options.full_vis:
        report.warn("fast_vis", "Fast VIS was used for preview. Rebuild with --full-vis for release.")
