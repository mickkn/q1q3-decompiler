"""
:File:      tests/integration.py

:Details:   Exercises native Q3/QL decompilation and Quake compilation,
            including curves, water, clipping, triggers, and leak handling.
            Run in the built image: python /checks/integration.py /work.

:Date:      2026-12-22
:Author:    Mick K
"""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile

from fixtures import box, write_fixture
from q1q3.model import ConversionError
from q1q3.pipeline import Options, convert
from q1q3.tools import inspect_bsp, validate_quake_bsp


def main():
    root = Path(sys.argv[1])
    root.mkdir(parents=True, exist_ok=True)
    source, assets = write_fixture(root / "fixture", with_patch=True)
    liquid = box((64, 16, 0), (112, 96, 16), "test/water").replace("test/water", "common/caulk", 1)
    playerclip = box((-112, -32, 0), (-96, 32, 64), "test/playerclip")
    source.write_text(source.read_text().replace(
        '"message" "test/brick stays in entity text"',
        '"message" "test/brick stays in entity text"\n' + liquid + playerclip
    ))
    source.write_text(
        source.read_text() + '{\n"classname" "trigger_teleport"\n"target" "dest"\n' +
        box((-112, 64, 0), (-80, 96, 64), "common/trigger") +
        '}\n{\n"classname" "misc_teleporter_dest"\n"targetname" "dest"\n"origin" "64 -64 48"\n}\n'
    )
    scripts = assets / "scripts"
    scripts.mkdir()
    (scripts / "common.shader").write_text(
        "textures/common/trigger { surfaceparm trigger surfaceparm nodraw surfaceparm nonsolid }\n"
        "textures/test/water { surfaceparm nonsolid surfaceparm water qer_editorimage textures/test/brick.tga }\n"
        "textures/test/playerclip { surfaceparm nonsolid surfaceparm playerclip surfaceparm nodraw }\n"
    )
    results = {}
    progress_events = []
    report = convert(Options(source, root / "from-map", assets=[assets], compile=True, patch_subdivisions=2,
                             skip_patches=False),
                     progress=lambda *event: progress_events.append(event))
    assert [event[0] for event in progress_events if event[0] in ("qbsp", "vis", "light")] == ["qbsp", "vis", "light"]
    validate_quake_bsp(root / "from-map" / "arena.bsp")
    assert report.metrics["output_brushes"] == 17
    assert struct.unpack_from("<ii", (root / "from-map" / "arena.bsp").read_bytes(), 4 + 14 * 8)[1] == 128
    results["map"] = report.metrics
    for game, version in (("quake3", 46), ("quakelive", 47)):
        base = root / game / "baseq3"
        maps = base / "maps"
        maps.mkdir(parents=True)
        shutil.copytree(assets / "textures", base / "textures")
        shutil.copytree(scripts, base / "scripts")
        target = maps / "arena.map"
        shutil.copyfile(source, target)
        command = ["q3map2", "-fs_basepath", str(base.parent), "-fs_game", "baseq3",
                   "-game", game, "-meta", str(target)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        (root / f"build-{game}.log").write_text(result.stdout + result.stderr)
        assert result.returncode == 0, result.stdout + result.stderr
        bsp = target.with_suffix(".bsp")
        assert inspect_bsp(bsp.read_bytes())["version"] == version
        package = root / f"{game}.pk3"
        with zipfile.ZipFile(package, "w") as archive:
            archive.write(bsp, "maps/arena.bsp")
            for texture in (base / "textures").rglob("*"):
                if texture.is_file():
                    archive.write(texture, texture.relative_to(base).as_posix())
            archive.write(base / "scripts" / "common.shader", "scripts/common.shader")
        output = root / f"from-{game}"
        report = convert(Options(package, output, compile=True, patch_subdivisions=2, skip_patches=False))
        validate_quake_bsp(output / "arena.bsp")
        compiled = (output / "arena.bsp").read_bytes()
        leaf_offset, leaf_size = struct.unpack_from("<ii", compiled, 4 + 10 * 8)
        assert any(struct.unpack_from("<i", compiled, pos)[0] == -3
                   for pos in range(leaf_offset, leaf_offset + leaf_size, 28)), "Water contents were lost."
        assert report.metrics["compiled"] and report.metrics["missing_textures"] == 0
        assert report.metrics["source_patches"] > 0
        assert struct.unpack_from("<ii", (output / "arena.bsp").read_bytes(), 4 + 14 * 8)[1] == 128
        results[game] = report.metrics
    leaked = root / "leaked.map"
    text = source.read_text()
    # Remove the ceiling slab from the source room.
    leaked.write_text(text.replace(box((-144, -144, 128), (144, 144, 144)), "", 1))
    try:
        convert(Options(leaked, root / "from-leaked", assets=[assets], compile=True))
    except ConversionError as exc:
        assert "leak" in str(exc).casefold() or "portal" in str(exc).casefold()
        failure = json.loads((root / "from-leaked" / "report.json").read_text())
        assert failure["status"] == "failed"
        assert not any(stage["tool"] in ("vis", "light") for stage in failure["stages"])
    else:
        raise AssertionError("Leaked map was incorrectly reported as compiled.")
    (root / "results.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
