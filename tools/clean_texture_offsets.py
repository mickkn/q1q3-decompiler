#!/usr/bin/env python3
"""Clean texture offsets and scale precision in an axial or Valve 220 MAP file."""

import argparse
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile


TOKEN = re.compile(
    r'//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[{}()[\]]|[^\s{}()[\]"]+',
    re.S,
)
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")


def is_number(token: str) -> bool:
    return bool(NUMBER.fullmatch(token)) and math.isfinite(float(token))


def trim_zeros(token: str) -> str:
    match = re.fullmatch(r"([^eE]+)([eE].*)?", token)
    mantissa, exponent = match.group(1), match.group(2) or ""
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
        if mantissa in ("", "+", "-"):
            mantissa += "0"
    return mantissa + exponent


def clean_axis_components(axes: list[list[float]]) -> list[list[float]]:
    cleaned = [[0 if abs(value) <= 0.00001 else value for value in axis] for axis in axes]
    if any(any(axis) and not any(clean) for axis, clean in zip(axes, cleaned)):
        return axes

    def cross(a: list[float], b: list[float]) -> tuple[float, float, float]:
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    if any(cross(*axes)) and not any(cross(*cleaned)):
        return axes
    return cleaned


def clean_offsets(text: str) -> tuple[str, int]:
    matches = [
        match for match in TOKEN.finditer(text)
        if not match.group().startswith(("//", "/*"))
    ]
    tokens = [match.group() for match in matches]
    changes = []

    def numeric_slice(start: int, length: int) -> bool:
        return len(tokens[start:start + length]) == length and all(
            is_number(token) for token in tokens[start:start + length]
        )

    for i, token in enumerate(tokens):
        if token != "(" or i + 20 >= len(tokens):
            continue
        if not all(
            tokens[i + n] == "(" and numeric_slice(i + n + 1, 3) and tokens[i + n + 4] == ")"
            for n in (0, 5, 10)
        ):
            continue
        if tokens[i + 15] in ("(", ")", "[", "]", "{", "}"):
            continue

        start = i + 16
        if tokens[start] == "[":
            if (i + 30 >= len(tokens) or tokens[start + 5] != "]"
                    or tokens[start + 6] != "[" or tokens[start + 11] != "]"
                    or not numeric_slice(start + 1, 4) or not numeric_slice(start + 7, 4)
                    or not numeric_slice(start + 12, 3)):
                continue
            offsets = (start + 4, start + 10)
            scales = (start + 13, start + 14)
            projection = (*range(start + 1, start + 5), *range(start + 7, start + 11),
                          *range(start + 12, start + 15))
            axis_indices = (range(start + 1, start + 4), range(start + 7, start + 10))
        else:
            if not numeric_slice(start, 5):
                continue
            offsets = (start, start + 1)
            scales = (start + 3, start + 4)
            projection = range(start, start + 5)
            axis_indices = ()

        replacements = {index: trim_zeros(tokens[index]) for index in projection}
        if axis_indices:
            axes = [[float(tokens[index]) for index in indices] for indices in axis_indices]
            for indices, axis, cleaned in zip(axis_indices, axes, clean_axis_components(axes)):
                for index, value, clean in zip(indices, axis, cleaned):
                    if value != clean:
                        replacements[index] = "0"
        for index in offsets:
            value = float(tokens[index])
            nearest = math.floor(abs(value) / 2 + 0.5) * 2
            if value < 0:
                nearest = -nearest
            replacements[index] = str(nearest)

        for index in scales:
            value = float(tokens[index])
            for decimals in range(4):
                rounded = round(value, decimals)
                if rounded and rounded != value and abs(value - rounded) <= 0.000001:
                    replacements[index] = f"{rounded:.{decimals}f}"
                    break

        for index in sorted(replacements):
            if tokens[index] != replacements[index]:
                changes.append((matches[index].start(), matches[index].end(), replacements[index]))

    parts = []
    position = 0
    for start, end, replacement in changes:
        parts.extend((text[position:start], replacement))
        position = end
    parts.append(text[position:])
    return "".join(parts), len(changes)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map_file", type=Path, help="Input .map file")
    parser.add_argument("-o", "--output", type=Path, help="Output file (default: INPUT_cleaned.map)")
    parser.add_argument("--overwrite", action="store_true",
                        help="Replace the output file if it already exists")
    args = parser.parse_args()
    output = args.output or args.map_file.with_name(args.map_file.stem + "_cleaned.map")
    if output.resolve() == args.map_file.resolve():
        parser.error("Output must be different from the input file.")

    try:
        text = args.map_file.read_bytes().decode("utf-8", errors="surrogateescape")
        cleaned, count = clean_offsets(text)
        data = cleaned.encode("utf-8", errors="surrogateescape")
        if args.overwrite:
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    handle.write(data)
                if output.exists():
                    shutil.copymode(output, temporary)
                temporary.replace(output)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        else:
            with output.open("xb") as handle:
                handle.write(data)
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {output} ({count} texture projection values cleaned).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
