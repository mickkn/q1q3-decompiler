"""
:File:      tests/fixtures.py

:Details:   Generates original synthetic room geometry, curved patches,
            and texture fixtures without commercial map or texture data.

:Date:      2026-12-22
:Author:    Mick K
"""

from pathlib import Path

from PIL import Image


def box(mins, maxs, texture="test/brick"):
    x, y, z = mins
    X, Y, Z = maxs
    planes = [
        ((x, y, z), (x, Y, z), (x, Y, Z)),
        ((X, y, z), (X, y, Z), (X, Y, Z)),
        ((x, y, z), (x, y, Z), (X, y, Z)),
        ((x, Y, z), (X, Y, z), (X, Y, Z)),
        ((x, y, z), (X, y, z), (X, Y, z)),
        ((x, y, Z), (x, Y, Z), (X, Y, Z)),
    ]
    return "{\n" + "\n".join(
        " ".join("( %s %s %s )" % point for point in plane) + f" {texture} 16 8 0 0.5 0.5 0 0 0"
        for plane in planes
    ) + "\n}\n"


def room_text(with_patch=False):
    slabs = [
        ((-144, -144, -16), (144, 144, 0)),
        ((-144, -144, 128), (144, 144, 144)),
        ((-144, -144, 0), (-128, 144, 128)),
        ((128, -144, 0), (144, 144, 128)),
        ((-128, -144, 0), (128, -128, 128)),
        ((-128, 128, 0), (128, 144, 128)),
    ]
    result = '{\n"classname" "worldspawn"\n"message" "test/brick stays in entity text"\n'
    result += "".join(box(*slab) for slab in slabs)
    if with_patch:
        rows = []
        for x in (-48, 0, 48):
            points = [f"( {x} {y} {16 if x == 0 else 8} {(x + 48) / 96} {(y + 48) / 96} )"
                      for y in (-48, 0, 48)]
            rows.append("( " + " ".join(points) + " )")
        result += "{\npatchDef2\n{\ntest/brick\n( 3 3 0 0 0 )\n(\n" + "\n".join(rows) + "\n)\n}\n}\n"
    result += '}\n{\n"classname" "info_player_deathmatch"\n"origin" "-88 -88 48"\n"angle" "90"\n}\n'
    result += '{\n"classname" "light"\n"origin" "0 0 96"\n"light" "300"\n}\n'
    result += '{\n"classname" "weapon_railgun"\n"origin" "64 0 32"\n}\n'
    return result


def write_fixture(directory: Path, with_patch=False) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "arena.map"
    source.write_text(room_text(with_patch), encoding="utf-8")
    assets = directory / "assets"
    texture = assets / "textures" / "test" / "brick.tga"
    texture.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (128, 64), (120, 65, 35))
    for x in range(128):
        for y in range(64):
            if y % 16 == 0 or (x + (16 if (y // 16) % 2 else 0)) % 32 == 0:
                image.putpixel((x, y), (45, 40, 35))
    image.save(texture)
    return source, assets
