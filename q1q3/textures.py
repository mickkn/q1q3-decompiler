"""
:File:      q1q3/textures.py

:Details:   Assigns portable texture names, resizes and quantizes images,
            adjusts face projections, and writes Quake WAD2 miptextures.

:Date:      2026-12-22
:Author:    Mick K
"""

import csv
import hashlib
import io
import math
from pathlib import Path
import re
import struct

from PIL import Image, ImageDraw
from vgio import quake

from .assets import Assets, material
from .mapfile import Face
from .model import ConversionError, Report

SPECIAL = {
    "__q1q3_skip": "skip",
    "common/caulk": "skip", "common/nodraw": "skip", "common/skip": "skip",
    "common/clip": "clip", "common/playerclip": "clip", "common/full_clip": "clip",
    "common/hint": "hint", "common/hintlocal": "hint", "common/origin": "origin",
    "common/trigger": "trigger",
}
NONPLAYER_CLIP = {"common/botclip", "common/weapclip", "common/weaponclip", "common/missileclip"}
VOLUME_ONLY = {"common/areaportal", "common/nodrop", "common/fog"}


def load_mapping(path: Path | None, mapping: dict[str, str] | None = None) -> dict[str, str]:
    result = dict(mapping or {})
    if path is None:
        return result
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for line, row in enumerate(csv.reader(handle, delimiter=";"), 1):
            if not row or not any(cell.strip() for cell in row) or row[0].startswith("#"):
                continue
            if row[0].strip().casefold() == "q3tex":
                continue
            if len(row) < 2:
                raise ConversionError(f"{path.name}:{line}: expected source;target.")
            source, target = material(row[0].strip()), row[1].strip()
            if target.startswith("#"):
                target = "*" + target[1:]
            if not re.fullmatch(r"[A-Za-z0-9_+*!~.@-]{1,15}", target):
                raise ConversionError(f"{path.name}:{line}: WAD name must be 1-15 ASCII texture characters.")
            result[source] = target
    return result


def palette_image() -> Image.Image:
    palette = [component for color in quake.palette for component in color]
    image = Image.new("P", (16, 16))
    # Ordinary Q3 images must not acquire Quake's fullbright pixels by accident.
    image.putpalette(palette[:224 * 3] + palette[:3] * 32)
    return image


def quantize(image: Image.Image) -> Image.Image:
    indexed = image.convert("RGB").quantize(palette=palette_image(), dither=Image.Dither.FLOYDSTEINBERG)
    return indexed.point(list(range(224)) + [0] * 32)


def placeholder() -> Image.Image:
    image = Image.new("RGB", (64, 64), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 31, 31), fill=(200, 30, 180))
    draw.rectangle((32, 32, 63, 63), fill=(200, 30, 180))
    return image


def dimension(value: int, maximum: int) -> int:
    return max(16, min(maximum, 2 ** round(math.log2(value))))


class Textures:
    def __init__(self, assets: Assets, mapping: dict[str, str], output: Path, maximum: int, report: Report):
        self.assets = assets
        self.mapping = mapping
        self.output = output
        self.maximum = maximum
        self.report = report
        self.cache: dict[str, tuple[str, int, int, int, int]] = {}
        self.names: dict[str, str] = {name: "" for name in ("skip", "clip", "hint", "origin", "trigger")}
        self.images: dict[str, Image.Image] = {}

    def utility(self, name: str) -> tuple[str, int, int, int, int]:
        if name not in self.images:
            self.images[name] = Image.new("RGB", (64, 64), (80, 80, 80))
        return name, 64, 64, 64, 64

    def get(self, texture: str) -> tuple[str, int, int, int, int]:
        source = material(texture)
        if source in self.cache:
            return self.cache[source]
        if source in SPECIAL:
            result = self.utility(SPECIAL[source])
            self.cache[source] = result
            return result
        # Already-converted Quake maps may contain these compiler textures.
        if source in ("skip", "clip", "hint", "origin", "trigger"):
            return self.utility(source)
        shader = self.assets.shaders.get(source)
        parms = shader.surfaceparms if shader else set()
        if "playerclip" in parms:
            result = self.utility("clip")
            self.cache[source] = result
            return result
        name = self.mapping.get(source)
        if name is None:
            base = re.sub(r"[^A-Z0-9_]", "_", source.rsplit("/", 1)[-1].upper()) or "TEXTURE"
            name = base[:15]
        prefix = next(("*" + liquid for liquid in ("lava", "slime", "water") if liquid in parms), "")
        if "sky" in parms or source.startswith(("skies/", "sky/")):
            prefix = "sky"
        if prefix and not name.casefold().startswith(prefix):
            name = (prefix + "_" + name)[:15]
        if name.casefold() in self.names and self.names[name.casefold()] != source:
            original = name
            name = name[:8] + "_" + hashlib.sha256(source.encode()).hexdigest()[:6]
            self.report.warn("texture_name_collision", "Conflicting WAD names were disambiguated.", f"{source}: {original} -> {name}")
        if name.casefold() in self.names and self.names[name.casefold()] != source:
            raise ConversionError(f"Cannot allocate a unique WAD name for {source}.")
        self.names[name.casefold()] = source
        found = self.assets.resolve(source)
        if found:
            with Image.open(io.BytesIO(found[1].read())) as opened:
                opened.load()
                old_width, old_height = opened.size
                if "A" in opened.getbands() or "transparency" in opened.info:
                    self.report.warn("transparency", "Transparency is flattened; rebuild fences/grates for the target engine.", source)
                rgba = opened.convert("RGBA")
                image = Image.new("RGB", rgba.size, (0, 0, 0))
                image.paste(rgba, mask=rgba.getchannel("A"))
        else:
            image = placeholder()
            old_width, old_height = image.size
            self.report.warn("missing_texture", "Missing images use a checkerboard placeholder; UV scale is only an estimate.", source)
        width, height = dimension(old_width, self.maximum), dimension(old_height, self.maximum)
        if name.casefold().startswith("sky"):
            width, height = self.maximum, max(16, self.maximum // 2)
            self.report.warn("sky", "Quake sky needs a two-layer texture; this image is only an approximation.", source)
        if shader:
            self.report.warn("shader", "Only one shader image is baked; animation, blending, deformation and shader lighting need review.", source)
        image = image.resize((width, height), Image.Resampling.LANCZOS)
        folder = self.output / "textures"
        folder.mkdir(exist_ok=True)
        preview_name = name.replace("*", "#")
        if preview_name.split(".")[0].upper() in (
            {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
        ):
            preview_name = "_" + preview_name
        image.save(folder / (preview_name + ".png"))
        self.images[name] = image
        self.report.textures.append({
            "source": source, "target": name, "image": found[1].label if found else None,
            "original_size": [old_width, old_height], "size": [width, height],
            "preview": f"textures/{preview_name}.png",
        })
        result = name, old_width, old_height, width, height
        self.cache[source] = result
        return result

    def apply(self, face: Face) -> None:
        from .geometry import set_patch_uv

        name, old_width, old_height, width, height = self.get(face.texture)
        face.texture = name
        if face.uv:
            set_patch_uv(face, width, height)
        else:
            face.resize(width / old_width, height / old_height)
        face.flags.clear()

    def write_wad(self, path: Path) -> None:
        entries = []
        with path.open("wb") as handle:
            handle.write(struct.pack("<4sii", b"WAD2", len(self.images), 0))
            for name, image in sorted(self.images.items()):
                start = handle.tell()
                width, height = image.size
                mips = [
                    quantize(image.resize((width >> level, height >> level), Image.Resampling.LANCZOS)).tobytes()
                    for level in range(4)
                ]
                offsets = [40]
                for mip in mips[:-1]:
                    offsets.append(offsets[-1] + len(mip))
                encoded = name.encode("ascii").ljust(16, b"\0")
                handle.write(struct.pack("<16s6I", encoded, width, height, *offsets))
                for mip in mips:
                    handle.write(mip)
                entries.append((start, handle.tell() - start, encoded))
            directory = handle.tell()
            for offset, size, name in entries:
                handle.write(struct.pack("<iiiBB2x16s", offset, size, size, 68, 0, name))
            handle.seek(8)
            handle.write(struct.pack("<i", directory))
        with (path.parent / "texture-mapping.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, delimiter=";")
            writer.writerow(("Q3TEX", "Q1TEX"))
            writer.writerows((item["source"], item["target"]) for item in self.report.textures)
