"""
:File:      tests/test_conversion.py

:Details:   Covers map conversion, texture projections and WAD output,
            archive handling, gameplay contents, and failure reporting.

:Date:      2026-12-22
:Author:    Mick K
"""

import io
import json
from pathlib import Path
import struct
import zipfile

from PIL import Image
import pytest

from q1q3.assets import Assets, archive_map
from q1q3.cli import main
from q1q3.geometry import cross, dot, patch_brushes, set_patch_uv, sub
from q1q3.mapfile import Parser, render
from q1q3.model import ConversionError, Report
from q1q3.pipeline import Options, convert
from q1q3.textures import Textures, load_mapping
from q1q3.tools import inspect_bsp
from fixtures import box, room_text, write_fixture


def test_conversion_preserves_entities_and_texture_coverage_and_wad(tmp_path):
    source, assets = write_fixture(tmp_path)
    output = tmp_path / "out"
    report = convert(Options(source, output, assets=[assets], max_texture_size=64))
    result = Parser((output / "arena.map").read_text()).parse()
    face = result[0].brushes[0].faces[0]
    assert result[0].properties["message"] == "test/brick stays in entity text"
    assert face.texture == "BRICK"
    assert face.projection == [8, 8, 0, 1, 0.5]
    assert result[-1].properties["classname"] == "weapon_supernailgun"
    data = (output / "arena.wad").read_bytes()
    magic, count, directory = struct.unpack_from("<4sii", data)
    assert (magic, count) == (b"WAD2", 1)
    offset, size, disk_size, kind, compression, name = struct.unpack_from("<iiiBB2x16s", data, directory)
    assert kind == 68 and compression == 0 and size == disk_size
    mip_name, width, height, *offsets = struct.unpack_from("<16s6I", data, offset)
    assert mip_name == name == b"BRICK".ljust(16, b"\0")
    assert (width, height) == (64, 64)
    assert offsets == [40, 4136, 5160, 5416]
    assert size == 40 + sum((64 >> i) ** 2 for i in range(4))
    assert max(data[offset + 40:offset + size]) < 224
    assert report.metrics["missing_textures"] == 0
    assert json.loads((output / "report.json").read_text())["status"] == "needs_attention"


def test_conversion_progress_counts_completed_work(tmp_path):
    source, assets = write_fixture(tmp_path, with_patch=True)
    events = []
    convert(Options(source, tmp_path / "out", assets=[assets], patch_subdivisions=1, skip_patches=False),
            progress=lambda *event: events.append(event))
    phases = list(dict.fromkeys(event[0] for event in events))
    assert phases == ["read", "assets", "import", "geometry", "textures", "write"]
    patches = [event for event in events if event[0] == "geometry" and event[2] is not None]
    assert patches[0][2:] == (0, 1) and patches[-1][2:] == (1, 1)
    faces = [event for event in events if event[0] == "textures"]
    assert faces[0][2:] == (0, 46)
    assert faces[-1][2:] == (46, 46)
    assert [event[2] for event in faces] == list(range(47))


def test_valve220_resize_keeps_normalized_uv(tmp_path):
    source, assets = write_fixture(tmp_path)
    entities = Parser(source.read_text()).parse()
    face = entities[0].brushes[0].faces[0]
    face.axes = [[0, 1, 0, 16], [0, 0, -1, 8]]
    face.projection = [0, 0.5, 0.5]
    source.write_text(render(entities))
    convert(Options(source, tmp_path / "out", assets=[assets], max_texture_size=64))
    final = Parser((tmp_path / "out" / "arena.map").read_text()).parse()[0].brushes[0].faces[0]
    for point in face.points:
        for axis, old_size, new_size in zip(range(2), (128, 64), (64, 64)):
            before = (dot(tuple(face.axes[axis][:3]), point) / face.projection[-2 + axis] + face.axes[axis][3]) / old_size
            after = (dot(tuple(final.axes[axis][:3]), point) / final.projection[-2 + axis] + final.axes[axis][3]) / new_size
            assert after == pytest.approx(before)


@pytest.mark.parametrize(("axes", "projection", "expected_axes", "expected_projection"), [
    (None, [255.99963379, 128.00003052, 0.00003, 1, 1], None, [256, 128, 0.00003, 1, 1]),
    ([[0.99997, 0, 0, -255.99963379], [0, 1, 0, 128.00003052]], [0, 1, 1],
     [[0.99997, 0, 0, -256], [0, 1, 0, 128]], [0, 1, 1]),
    (None, [63, -63, 0, 0.50000006, 0.333333333], None, [64, -64, 0, 0.5, 0.333333333]),
    ([[1, 0, 0, 12.25], [0, 1, 0, -5.0011]], [0, 0.50000006, 0.0000001],
     [[1, 0, 0, 12], [0, 1, 0, -6]], [0, 0.5, 0.0000001]),
    ([[-1, 0.00000127, -0.00000509, 0], [0, 1, 0.000011, 0]], [0, 1, 1],
     [[-1, 0, 0, 0], [0, 1, 0.000011, 0]], [0, 1, 1]),
    ([[1, 0.00000026, 0, 0], [1, 0, 0, 0]], [0, 1, 1],
     [[1, 0.00000026, 0, 0], [1, 0, 0, 0]], [0, 1, 1]),
    ([[0.00000026, 0, 0, 0], [0, 1, 0, 0]], [0, 1, 1],
     [[0.00000026, 0, 0, 0], [0, 1, 0, 0]], [0, 1, 1]),
])
def test_face_render_cleans_texture_offsets_and_scales(axes, projection, expected_axes, expected_projection):
    face = Parser(room_text()).parse()[0].brushes[0].faces[0]
    face.axes = axes
    face.projection = projection

    result = Parser(face.render()).face()

    assert result.axes == expected_axes
    assert result.projection == expected_projection


def test_conversion_cleans_texture_offsets_after_resizing(tmp_path):
    source, assets = write_fixture(tmp_path)
    source.write_text(source.read_text().replace(
        "test/brick 16 8 0 0.5 0.5", "test/brick 511.99926758 128.00003052 0 0.5 0.5"
    ))
    output = tmp_path / "out"

    convert(Options(source, output, assets=[assets], max_texture_size=64))

    face = Parser((output / "arena.map").read_text()).parse()[0].brushes[0].faces[0]
    assert face.projection[:2] == [256, 128]


def test_patch_brushes_are_closed_and_preserve_uv():
    patch = Parser(room_text(with_patch=True)).parse()[0].patches[0]
    brushes, degenerate = patch_brushes(patch, 2, 2)
    assert len(brushes) == 8 and degenerate == 0
    for brush in brushes:
        assert len(brush.faces) == 5
        vertices = {point for face in brush.faces for point in face.points}
        assert len(vertices) == 6
        for face in brush.faces:
            normal = cross(sub(face.points[1], face.points[0]), sub(face.points[2], face.points[0]))
            assert all(dot(normal, sub(vertex, face.points[0])) >= -1e-6 for vertex in vertices)
        front = brush.faces[0]
        set_patch_uv(front, 128, 64)
        for point, uv in zip(front.points, front.uv):
            for axis, size in enumerate((128, 64)):
                assert dot(tuple(front.axes[axis][:3]), point) + front.axes[axis][3] == pytest.approx(uv[axis] * size)


def test_valve220_conversion_keeps_generated_patch_faces_in_valve_format(tmp_path):
    source, assets = write_fixture(tmp_path, with_patch=True)
    entities = Parser(source.read_text()).parse()
    for entity in entities:
        for brush in entity.brushes:
            for face in brush.faces:
                face.axes = [[1, 0, 0, 0], [0, 1, 0, 0]]
                face.projection = [0, 1, 1]
    source.write_text(render(entities))

    output = tmp_path / "out"
    convert(Options(source, output, assets=[assets], patch_subdivisions=1, skip_patches=False))
    result = Parser((output / "arena.map").read_text()).parse()

    assert all(
        face.axes is not None
        for entity in result for brush in entity.brushes for face in brush.faces
    )


def test_cli_can_omit_patches_and_reports_manual_rebuild(tmp_path):
    source, assets = write_fixture(tmp_path, with_patch=True)
    output = tmp_path / "out"

    assert main([
        "convert", str(source), "--output", str(output), "--assets", str(assets),
    ]) == 0

    result = Parser((output / "arena.map").read_text()).parse()
    report = json.loads((output / "report.json").read_text())
    assert len(result[0].brushes) == 6
    assert report["metrics"]["source_patches"] == 1
    assert report["metrics"]["omitted_patches"] == 1
    assert report["issues"]["omitted_patch"]["count"] == 1


def test_cli_can_keep_patches_with_explicit_option(tmp_path):
    source, assets = write_fixture(tmp_path, with_patch=True)
    output = tmp_path / "out"

    assert main([
        "convert", str(source), "--output", str(output), "--assets", str(assets),
        "--keep-patches", "--patch-subdivisions", "1",
    ]) == 0

    result = Parser((output / "arena.map").read_text()).parse()
    report = json.loads((output / "report.json").read_text())
    assert len(result[0].brushes) == 8
    assert report["metrics"]["omitted_patches"] == 0
    assert report["issues"]["patch_approximation"]["count"] == 1


def test_missing_texture_is_visible_and_reported(tmp_path):
    source, _ = write_fixture(tmp_path)
    report = convert(Options(source, tmp_path / "out"))
    assert report.metrics["missing_textures"] == 1
    assert (tmp_path / "out" / "textures" / "BRICK.png").is_file()
    assert report.textures[0]["image"] is None


def test_pk3_selection_and_asset_precedence_and_traversal(tmp_path):
    first = tmp_path / "first.pk3"
    second = tmp_path / "second.pk3"
    with zipfile.ZipFile(first, "w") as archive:
        archive.writestr("maps/one.map", room_text())
        archive.writestr("maps/two.map", room_text())
        archive.writestr("textures/test/brick.tga", b"first")
    with zipfile.ZipFile(second, "w") as archive:
        archive.writestr("Textures/Test/Brick.TGA", b"second")
    with pytest.raises(ConversionError, match="--map-name"):
        archive_map(first, None)
    assert archive_map(first, "one")[0] == "maps/one.map"
    assets = Assets([first, second], Report("test"))
    assert assets.resolve("textures/TEST/brick")[1].read() == b"second"
    with zipfile.ZipFile(second, "w") as archive:
        archive.writestr("../escaped.tga", b"invalid")
    with pytest.raises(ConversionError, match="Unsafe"):
        Assets([second], Report("test"))


def test_shader_alias_and_name_collisions(tmp_path):
    source, assets_path = write_fixture(tmp_path)
    scripts = assets_path / "scripts"
    scripts.mkdir()
    (scripts / "alias.shader").write_text("""
        textures/test/alias {
            qer_editorimage textures/test/brick.tga
            { map $lightmap }
            { map textures/test/brick.tga }
        }
    """)
    report = Report(str(source))
    assets = Assets([assets_path], report)
    assert assets.resolve("test/alias")[0] == "textures/test/brick.tga"
    textures = Textures(assets, {"test/brick": "SAME", "test/alias": "SAME"}, tmp_path, 256, report)
    assert textures.get("test/brick")[0] == "SAME"
    assert textures.get("test/alias")[0] != "SAME"
    assert "texture_name_collision" in report.issues


def test_legacy_liquid_names_and_invalid_mapping(tmp_path):
    mapping = tmp_path / "names.csv"
    mapping.write_text("Q3TEX;Q1TEX\ntest/water;#WATER\n")
    assert load_mapping(mapping) == {"test/water": "*WATER"}
    mapping.write_text("test/water;../bad\n")
    with pytest.raises(ConversionError, match="WAD name"):
        load_mapping(mapping)


def test_unsupported_entities_do_not_create_solid_triggers(tmp_path):
    source, assets = write_fixture(tmp_path)
    source.write_text(source.read_text() + '{\n"classname" "trigger_unknown"\n' +
                      box((-16, -16, 0), (16, 16, 64)) + '}\n')
    report = convert(Options(source, tmp_path / "out", assets=[assets]))
    assert report.metrics["output_brushes"] == 6
    assert "unsupported_trigger" in report.issues


def test_nonsolid_volumes_do_not_become_walls(tmp_path):
    source, assets = write_fixture(tmp_path)
    text = source.read_text().replace(
        '"message" "test/brick stays in entity text"',
        '"message" "test/brick stays in entity text"\n' +
        box((-16, -16, 0), (16, 16, 64), "test/fog")
    )
    source.write_text(text)
    scripts = assets / "scripts"
    scripts.mkdir()
    (scripts / "fog.shader").write_text("textures/test/fog { surfaceparm fog surfaceparm nonsolid }")
    report = convert(Options(source, tmp_path / "out", assets=[assets]))
    assert report.metrics["output_brushes"] == 6
    assert "nonsolid_volume" in report.issues


def test_inspect_invalid_pk3_returns_cli_error(tmp_path, capsys):
    source = tmp_path / "invalid.pk3"
    source.write_bytes(b"not a zip")
    assert main(["inspect", str(source)]) == 1
    assert "q1q3:" in capsys.readouterr().err


def test_generated_curve_skip_texture_is_in_wad(tmp_path):
    source, assets = write_fixture(tmp_path, with_patch=True)
    output = tmp_path / "out"
    convert(Options(source, output, assets=[assets], patch_subdivisions=1, skip_patches=False))
    data = (output / "arena.wad").read_bytes()
    _, count, directory = struct.unpack_from("<4sii", data)
    names = {
        struct.unpack_from("<iiiBB2x16s", data, directory + i * 32)[-1].rstrip(b"\0")
        for i in range(count)
    }
    assert names == {b"BRICK", b"skip"}


def test_trigger_nonsolid_shader_keeps_trigger_bounds(tmp_path):
    source, assets = write_fixture(tmp_path)
    source.write_text(
        source.read_text() + '{\n"classname" "trigger_teleport"\n"target" "dest"\n' +
        box((-16, -16, 0), (16, 16, 64), "common/trigger") +
        '}\n{\n"classname" "misc_teleporter_dest"\n"targetname" "dest"\n"origin" "64 64 32"\n}\n'
    )
    scripts = assets / "scripts"
    scripts.mkdir()
    (scripts / "common.shader").write_text(
        "textures/common/trigger { surfaceparm trigger surfaceparm nodraw surfaceparm nonsolid }"
    )
    output = tmp_path / "out"
    report = convert(Options(source, output, assets=[assets]))
    result = Parser((output / "arena.map").read_text()).parse()
    trigger = next(entity for entity in result if entity.properties["classname"] == "trigger_teleport")
    assert len(trigger.brushes) == 1
    assert {face.texture for face in trigger.brushes[0].faces} == {"trigger"}
    assert report.metrics["missing_textures"] == 0
    assert "broken_target" not in report.issues


def test_nonsolid_liquid_and_playerclip_preserve_contents(tmp_path):
    source, assets = write_fixture(tmp_path)
    liquid = box((-48, -48, 0), (48, 48, 16), "test/water").replace("test/water", "common/caulk", 1)
    clip = box((64, -48, 0), (80, 48, 64), "test/playerclip")
    source.write_text(source.read_text().replace(
        '"message" "test/brick stays in entity text"',
        '"message" "test/brick stays in entity text"\n' + liquid + clip
    ))
    scripts = assets / "scripts"
    scripts.mkdir()
    (scripts / "contents.shader").write_text("""
        textures/test/water {
            surfaceparm nonsolid
            surfaceparm water
            qer_editorimage textures/test/brick.tga
        }
        textures/test/playerclip { surfaceparm nonsolid surfaceparm playerclip }
    """)
    output = tmp_path / "out"
    report = convert(Options(source, output, assets=[assets]))
    world = Parser((output / "arena.map").read_text()).parse()[0]
    assert len(world.brushes) == 8
    assert all(face.texture.startswith("*water") for face in world.brushes[0].faces)
    assert {face.texture for face in world.brushes[1].faces} == {"clip"}
    assert report.metrics["missing_textures"] == 0


def test_failure_retains_report_and_never_overwrites(tmp_path):
    source = tmp_path / "bad.map"
    source.write_text('{"classname" "worldspawn" { brushDef { } }}')
    output = tmp_path / "out"
    with pytest.raises(ConversionError, match="Unsupported geometry"):
        convert(Options(source, output))
    assert json.loads((output / "report.json").read_text())["status"] == "failed"
    with pytest.raises(ConversionError, match="not empty"):
        convert(Options(source, output))
    assert main(["convert", str(source), "-o", str(tmp_path / "cli")]) == 1


@pytest.mark.parametrize("version,game", [(46, "quake3"), (47, "quakelive")])
def test_bsp_version_detection_and_bounds(version, game):
    data = b"IBSP" + struct.pack("<i", version) + bytes(17 * 8)
    assert inspect_bsp(data)["format"] == game
    data = bytearray(data)
    struct.pack_into("<ii", data, 8, len(data), 10)
    with pytest.raises(ConversionError, match="out-of-bounds"):
        inspect_bsp(data)
