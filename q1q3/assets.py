"""
:File:      q1q3/assets.py

:Details:   Loads map and texture assets from directories and PK3 archives,
            validates archive paths, and resolves shader image references.

:Date:      2026-12-22
:Author:    Mick K
"""

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
import re
import zipfile

from .mapfile import tokens, unquote
from .model import ConversionError, Report

MAX_ENTRY = 256 * 1024 * 1024
MAX_ARCHIVE = 2 * 1024 * 1024 * 1024
IMAGE_EXTENSIONS = (".tga", ".png", ".jpg", ".jpeg", ".bmp", ".webp")


def safe_member(name: str) -> str:
    value = name.replace("\\", "/")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in value or "\x00" in value:
        raise ConversionError(f"Unsafe archive/asset path: {name!r}")
    return str(path)


def material(name: str) -> str:
    value = safe_member(name).casefold()
    if value.startswith("textures/"):
        value = value[9:]
    for extension in IMAGE_EXTENSIONS:
        if value.endswith(extension):
            return value[:-len(extension)]
    return value


def checked_archive(path: Path) -> list[zipfile.ZipInfo]:
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
    if len(entries) > 100_000 or sum(item.file_size for item in entries) > MAX_ARCHIVE:
        raise ConversionError(f"Archive exceeds 100,000 entries or 2 GiB unpacked: {path.name}")
    for item in entries:
        safe_member(item.filename)
        if item.file_size > MAX_ENTRY or item.flag_bits & 1:
            raise ConversionError(f"Encrypted or oversized archive entry: {item.filename}")
    return entries


@dataclass(frozen=True)
class Asset:
    path: Path
    member: str | None = None

    def read(self) -> bytes:
        if self.member:
            with zipfile.ZipFile(self.path) as archive:
                info = archive.getinfo(self.member)
                if info.file_size > MAX_ENTRY:
                    raise ConversionError(f"Asset exceeds 256 MiB: {self.member}")
                return archive.read(info)
        if self.path.stat().st_size > MAX_ENTRY:
            raise ConversionError(f"Asset exceeds 256 MiB: {self.path.name}")
        return self.path.read_bytes()

    @property
    def label(self) -> str:
        return f"{self.path.name}:{self.member}" if self.member else str(self.path)


@dataclass
class Shader:
    images: list[str] = field(default_factory=list)
    surfaceparms: set[str] = field(default_factory=set)


class Assets:
    def __init__(self, sources: list[Path], report: Report):
        self.files: dict[str, Asset] = {}
        self.shaders: dict[str, Shader] = {}
        for source in sources:
            self.add(source.resolve())
        self.load_shaders(report)

    def add(self, source: Path) -> None:
        if source.is_file() and source.suffix.casefold() == ".pk3":
            for entry in checked_archive(source):
                if not entry.is_dir():
                    name = safe_member(entry.filename).casefold()
                    if name.endswith(IMAGE_EXTENSIONS + (".shader",)):
                        self.files[name] = Asset(source, entry.filename)
        elif source.is_dir():
            paths = sorted(path for path in source.rglob("*") if path.is_file())
            for path in paths:
                if not path.resolve().is_relative_to(source):
                    raise ConversionError(f"Asset symlink escapes its directory: {path}")
                if path.suffix.casefold() == ".pk3":
                    self.add(path)
            for path in paths:
                if path.suffix.casefold() in IMAGE_EXTENSIONS + (".shader",):
                    name = path.relative_to(source).as_posix()
                    if source.name.casefold() in ("textures", "scripts"):
                        name = source.name + "/" + name
                    self.files[safe_member(name).casefold()] = Asset(path)
        else:
            raise ConversionError(f"Asset source is not a directory or PK3: {source}")

    def image(self, name: str) -> tuple[str, Asset] | None:
        base = material(name)
        for prefix in ("textures/", ""):
            for extension in IMAGE_EXTENSIONS:
                key = prefix + base + extension
                if key in self.files:
                    return key, self.files[key]
        return None

    def resolve(self, name: str) -> tuple[str, Asset] | None:
        shader = self.shaders.get(material(name))
        if shader:
            for candidate in shader.images:
                found = self.image(candidate)
                if found:
                    return found
        return self.image(name)

    def load_shaders(self, report: Report) -> None:
        for name, asset in self.files.items():
            if not name.endswith(".shader"):
                continue
            try:
                items = tokens(asset.read().decode("utf-8-sig", errors="replace"))
                index = 0
                while index < len(items):
                    shader_name = unquote(items[index])
                    index += 1
                    if index >= len(items) or items[index] != "{":
                        raise ConversionError(f"Expected shader block after {shader_name}.")
                    index += 1
                    depth = 1
                    shader = Shader()
                    preferred = []
                    fallback = []
                    while index < len(items) and depth:
                        token = items[index].casefold()
                        index += 1
                        if token == "{":
                            depth += 1
                        elif token == "}":
                            depth -= 1
                        elif token in ("qer_editorimage", "q3map_lightimage", "map", "clampmap", "surfaceparm"):
                            if index >= len(items):
                                raise ConversionError("Unterminated shader directive.")
                            value = unquote(items[index])
                            index += 1
                            if token == "surfaceparm":
                                shader.surfaceparms.add(value.casefold())
                            elif not value.startswith(("$", "*")) and value not in ("{", "}"):
                                if token == "qer_editorimage":
                                    preferred.append(value)
                                elif token == "q3map_lightimage":
                                    fallback.append(value)
                                else:
                                    shader.images.append(value)
                        elif token == "animmap" and index + 1 < len(items):
                            candidate = unquote(items[index + 1])
                            if candidate not in ("{", "}") and not candidate.startswith("$"):
                                shader.images.append(candidate)
                            index += 2
                        elif token == "skyparms" and index < len(items):
                            sky = unquote(items[index])
                            if sky not in ("-", "{", "}"):
                                fallback.append(sky + "_ft")
                    if depth:
                        raise ConversionError("Unterminated shader block.")
                    shader.images = preferred + shader.images + fallback
                    self.shaders[material(shader_name)] = shader
            except ConversionError as exc:
                report.warn("shader_parse", "Shader script could not be fully interpreted.", f"{name}: {exc}")

    def stage(self, directory: Path, materials: list[str]) -> None:
        selected = {name for name in self.files if name.endswith(".shader")}
        for name in materials:
            found = self.resolve(name)
            if found:
                selected.add(found[0])
            direct = self.image(name)
            if direct:
                selected.add(direct[0])
        for name in sorted(selected):
            target = directory / safe_member(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.files[name].read())
        scripts = directory / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        names = [str(PurePosixPath(name).with_suffix("")).removeprefix("scripts/") for name in selected
                 if name.startswith("scripts/") and name.endswith(".shader")]
        (scripts / "shaderlist.txt").write_text("\n".join(sorted(names)) + "\n", encoding="utf-8")


def archive_map(path: Path, name: str | None) -> tuple[str, bytes]:
    entries = [
        entry for entry in checked_archive(path)
        if not entry.is_dir() and entry.filename.casefold().endswith((".bsp", ".map"))
        and safe_member(entry.filename).casefold().startswith("maps/")
    ]
    if name:
        entries = [entry for entry in entries if PurePosixPath(entry.filename).stem.casefold() == name.casefold()]
    bsps = [entry for entry in entries if entry.filename.casefold().endswith(".bsp")]
    entries = bsps or entries
    if len(entries) != 1:
        choices = ", ".join(sorted({PurePosixPath(entry.filename).stem for entry in entries}))
        raise ConversionError(f"PK3 needs exactly one selected map. Use --map-name. Candidates: {choices or '(none)'}")
    entry = entries[0]
    return entry.filename, Asset(path, entry.filename).read()
