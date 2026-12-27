import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "clean_texture_offsets.py"


def test_standalone_cli_cleans_offsets_preserving_other_content(tmp_path):
    source = tmp_path / "input.map"
    original = (
        b'{\r\n"classname" "worldspawn"\r\n'
        b'"message" "( 0 0 0 ) ( 0 0 0 ) ( 0 0 0 ) tex 255.99963379 128.00003052 0 1 1"\r\n'
        b'// ( 0 0 0 ) ( 0 0 0 ) ( 0 0 0 ) tex 255.99963379 128.00003052 0 1 1\r\n'
        b'{\r\n'
        b'( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex 255.99963379 128.00003052 0.00003 1 1 0 0 0\r\n'
        b'( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) "some texture"\r\n'
        b'[ 0.99997 0 0 -255.99963379 ] [ 0 1 0 12.25 ] 0 1 1\r\n'
        b'( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex -5.0011 1.5 0 1 1\r\n'
        b'( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex 63 -63 0 1 1\r\n'
        b'}\r\n}\r\n'
    )
    source.write_bytes(original)

    result = subprocess.run([sys.executable, str(SCRIPT), str(source)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert "8 texture projection values cleaned" in result.stdout
    expected = original.replace(
        b'tex 255.99963379 128.00003052 0.00003', b'tex 256 128 0.00003'
    ).replace(b'0 -255.99963379 ]', b'0 -256 ]').replace(
        b'0 1 0 12.25 ]', b'0 1 0 12 ]'
    ).replace(b'tex -5.0011 1.5 0', b'tex -6 2 0').replace(
        b'tex 63 -63 0', b'tex 64 -64 0'
    )
    assert (tmp_path / "input_cleaned.map").read_bytes() == expected
    assert source.read_bytes() == original


def test_standalone_cli_cleans_scale_noise_without_zeroing_or_rounding_other_scales(tmp_path):
    source = tmp_path / "input.map"
    source.write_text(
        '( -544 -1216 128 ) ( -544 -1248 128 ) ( -320 -1248 128 ) '
        'SPIDERTRIM [ -1.0000 -0.00000127 0.00000509 127.99957 ] [ 0 1 0.000011 1 ] 0.000 0.50000006 0.50000000\n'
        '( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex 0 0 0 0.333333333 0.0000001\n'
        '( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex [ 1 0.00000026 0 0 ] [ 1 0 0 0 ] 0 1 1\n'
        '( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex [ 0.00000026 0 0 0 ] [ 0 1 0 0 ] 0 1 1\n'
    )

    result = subprocess.run([sys.executable, str(SCRIPT), str(source)], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    output = (tmp_path / "input_cleaned.map").read_text()
    assert '[ -1 0 0 128 ] [ 0 1 0.000011 2 ] 0 0.5 0.5' in output
    assert 'tex 0 0 0 0.333333333 0.0000001' in output
    assert 'tex [ 1 0.00000026 0 0 ] [ 1 0 0 0 ] 0 1 1' in output
    assert 'tex [ 0.00000026 0 0 0 ] [ 0 1 0 0 ] 0 1 1' in output


def test_standalone_cli_refuses_to_overwrite(tmp_path):
    source = tmp_path / "input.map"
    output = tmp_path / "output.map"
    source.write_text("test")
    output.write_text("keep")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "--output", str(output)],
        capture_output=True, text=True,
    )

    assert result.returncode != 0
    assert output.read_text() == "keep"


def test_standalone_cli_overwrites_default_output_when_requested(tmp_path):
    source = tmp_path / "input.map"
    output = tmp_path / "input_cleaned.map"
    source.write_text('( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex 63 0 0 1 1\n')
    output.write_text("old output")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "--overwrite"],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    assert output.read_text().endswith('tex 64 0 0 1 1\n')
    assert source.read_text().endswith('tex 63 0 0 1 1\n')


def test_standalone_cli_overwrites_selected_output_when_requested(tmp_path):
    source = tmp_path / "input.map"
    output = tmp_path / "output.map"
    source.write_text('( 0 0 0 ) ( 1 0 0 ) ( 0 1 0 ) tex 63 0 0 1 1\n')
    output.write_text("old output")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "--output", str(output), "--overwrite"],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    assert output.read_text().endswith('tex 64 0 0 1 1\n')
    assert source.read_text().endswith('tex 63 0 0 1 1\n')


def test_standalone_cli_rejects_input_as_output_even_with_overwrite(tmp_path):
    source = tmp_path / "input.map"
    source.write_text("original")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "--output", str(source), "--overwrite"],
        capture_output=True, text=True,
    )

    assert result.returncode != 0
    assert source.read_text() == "original"
